import AVFoundation
import CoreImage
import CoreText
import Foundation
import ImageIO
import OSLog
import QuartzCore
import ScreenCaptureKit
import UniformTypeIdentifiers
import Vision

private final class CutoutCamera: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    static let width = 384
    static let height = 288
    private let queue = DispatchQueue(label: "christmastree.camera", qos: .userInitiated)
    private let lock = NSLock()
    private var requested = false
    private var includesBackground = false
    private var token = 0
    private var status: Int32 = 0
    private var frame: Data?
    private var revision: Int32 = 0
    private var session: AVCaptureSession?
    private var output: AVCaptureVideoDataOutput?
    private let segmentation = VNGeneratePersonSegmentationRequest()
    private let vision = VNSequenceRequestHandler()
    private let context = CIContext(options: [.outputPremultiplied: false])
    private let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
    private let bounds = CGRect(x: 0, y: 0, width: width, height: height)

    override init() {
        super.init()
        segmentation.qualityLevel = .balanced
        segmentation.outputPixelFormat = kCVPixelFormatType_OneComponent8
    }

    func setEnabled(_ enabled: Bool) {
        lock.lock()
        token += 1
        let request = token
        requested = enabled
        status = enabled ? 1 : 0
        frame = nil
        lock.unlock()

        guard enabled else {
            queue.async { self.stopSession() }
            return
        }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            queue.async { self.startSession(request) }
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { granted in
                if granted {
                    self.queue.async { self.startSession(request) }
                } else {
                    self.updateStatus(-1, for: request)
                }
            }
        default:
            updateStatus(-1, for: request)
        }
    }

    func setBackground(_ enabled: Bool) {
        lock.lock()
        includesBackground = enabled
        lock.unlock()
    }

    private func updateStatus(_ value: Int32, for request: Int) {
        lock.lock()
        if token == request, requested { status = value }
        lock.unlock()
    }

    func currentStatus() -> Int32 {
        lock.lock()
        defer { lock.unlock() }
        return status
    }

    func copyFrame(_ destination: UnsafeMutableRawPointer, _ after: Int32) -> Int32 {
        lock.lock()
        let nextFrame = requested && revision != after ? frame : nil
        let nextRevision = revision
        lock.unlock()
        guard let nextFrame else { return after }
        nextFrame.copyBytes(to: destination.assumingMemoryBound(to: UInt8.self), count: nextFrame.count)
        return nextRevision
    }

    private func startSession(_ request: Int) {
        lock.lock()
        let shouldStart = requested && token == request
        lock.unlock()
        guard shouldStart else { return }
        stopSession()

        guard let camera = AVCaptureDevice.default(for: .video),
              let input = try? AVCaptureDeviceInput(device: camera) else {
            updateStatus(-2, for: request)
            return
        }
        let capture = AVCaptureSession()
        if capture.canSetSessionPreset(.vga640x480) { capture.sessionPreset = .vga640x480 }
        let video = AVCaptureVideoDataOutput()
        video.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        video.alwaysDiscardsLateVideoFrames = true
        guard capture.canAddInput(input), capture.canAddOutput(video) else {
            updateStatus(-2, for: request)
            return
        }
        capture.addInput(input)
        capture.addOutput(video)
        video.setSampleBufferDelegate(self, queue: queue)
        session = capture
        output = video
        capture.startRunning()
        updateStatus(capture.isRunning ? 2 : -2, for: request)
    }

    private func stopSession() {
        output?.setSampleBufferDelegate(nil, queue: nil)
        session?.stopRunning()
        session = nil
        output = nil
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard output === self.output, let pixels = CMSampleBufferGetImageBuffer(sample) else { return }
        lock.lock()
        let request = token
        let active = requested
        let withBackground = includesBackground
        lock.unlock()
        guard active else { return }
        let image = CIImage(cvPixelBuffer: pixels)
        let portrait: CIImage
        if withBackground {
            portrait = image
        } else {
            do {
                try vision.perform([segmentation], on: pixels, orientation: .up)
            } catch {
                return
            }
            guard let maskBuffer = segmentation.results?.first?.pixelBuffer else { return }
            let mask = CIImage(cvPixelBuffer: maskBuffer)
            let fittedMask = mask.transformed(by: CGAffineTransform(
                scaleX: image.extent.width / mask.extent.width,
                y: image.extent.height / mask.extent.height))
            let clear = CIImage(color: .clear).cropped(to: image.extent)
            portrait = image.applyingFilter("CIBlendWithMask", parameters: [
                kCIInputBackgroundImageKey: clear, kCIInputMaskImageKey: fittedMask,
            ])
        }
        let scale = max(bounds.width / image.extent.width, bounds.height / image.extent.height)
        let resized = portrait.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
        let centered = resized.transformed(by: CGAffineTransform(
            translationX: (bounds.width - resized.extent.width) / 2,
            y: (bounds.height - resized.extent.height) / 2))
        let mirrored = centered.transformed(by: CGAffineTransform(
            a: -1, b: 0, c: 0, d: 1, tx: bounds.width, ty: 0))
        var bytes = Data(count: Self.width * Self.height * 4)
        bytes.withUnsafeMutableBytes { buffer in
            context.render(mirrored, toBitmap: buffer.baseAddress!, rowBytes: Self.width * 4,
                           bounds: bounds, format: .RGBA8, colorSpace: colorSpace)
        }
        lock.lock()
        if requested && token == request && withBackground == includesBackground {
            revision += 1
            frame = bytes
        }
        lock.unlock()
    }
}

private final class WindowRecording: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    private let queue = DispatchQueue(label: "christmastree.recording", qos: .utility)
    private let available = DispatchSemaphore(value: 1)
    private let lock = NSLock()
    private var status: Int32 = 0
    private var writer: AVAssetWriter?
    private var stream: AVAssetWriterInput?
    private var frames: AVAssetWriterInputPixelBufferAdaptor?
    private var url: URL?
    private var width = 0
    private var height = 0
    private var lastTime = CMTime.invalid
    private var frameCount = 0
    private var finishing: DispatchGroup?
    private var audioInput: AVAssetWriterInput?
    private var audioCapture: SCStream?
    private var audioSession: UUID?
    private var audioOrigin = CMTime.invalid
    private var audioStatus: Int32 = 0
    private var hasWrittenAudio = false

    func currentAudioStatus() -> Int32 {
        lock.lock()
        defer { lock.unlock() }
        return audioStatus
    }

    private func setAudioStatus(_ value: Int32) {
        lock.lock()
        audioStatus = value
        lock.unlock()
    }

    private func startSystemAudio() {
        let session = UUID()
        audioSession = session
        setAudioStatus(1)
        Task {
            do {
                let content = try await SCShareableContent.excludingDesktopWindows(
                    true, onScreenWindowsOnly: true)
                guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() })
                    ?? content.displays.first else {
                    throw NSError(domain: "ChristmasTree.SystemAudio", code: 1,
                                  userInfo: [NSLocalizedDescriptionKey: "No display available for system audio"])
                }
                let filter = SCContentFilter(display: display, excludingWindows: [])
                let configuration = SCStreamConfiguration()
                configuration.capturesAudio = true
                configuration.excludesCurrentProcessAudio = false
                configuration.sampleRate = 48_000
                configuration.channelCount = 2
                configuration.width = 64
                configuration.height = 64
                configuration.minimumFrameInterval = CMTime(value: 1, timescale: 1)
                let capture = SCStream(filter: filter, configuration: configuration, delegate: self)
                try capture.addStreamOutput(self, type: .audio, sampleHandlerQueue: queue)
                let active = queue.sync {
                    guard audioSession == session else { return false }
                    audioCapture = capture
                    return true
                }
                guard active else { return }
                try await capture.startCapture()
                // Stop a stream that finished connecting after its recording already ended.
                if !queue.sync(execute: { audioSession == session }) {
                    try? await capture.stopCapture()
                }
            } catch {
                queue.async {
                    guard self.audioSession == session else { return }
                    self.audioCapture = nil
                    self.reportAudioError(error)
                }
            }
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard type == .audio, audioCapture === stream else { return }
        appendAudio(sample)
    }

    private func appendAudio(_ sample: CMSampleBuffer) {
        guard currentStatus() == 1, let audioInput, audioInput.isReadyForMoreMediaData else { return }
        let timestamp = sample.presentationTimeStamp - audioOrigin
        guard timestamp.isNumeric, timestamp >= .zero else { return }
        var timing = CMSampleTimingInfo()
        guard CMSampleBufferGetSampleTimingInfo(sample, at: 0, timingInfoOut: &timing) == noErr else { return }
        timing.presentationTimeStamp = timestamp
        timing.decodeTimeStamp = .invalid
        var shifted: CMSampleBuffer?
        if CMSampleBufferCreateCopyWithNewTiming(allocator: kCFAllocatorDefault, sampleBuffer: sample,
                                                 sampleTimingEntryCount: 1, sampleTimingArray: &timing,
                                                 sampleBufferOut: &shifted) == noErr,
           let shifted, audioInput.append(shifted) {
            hasWrittenAudio = true
            if currentAudioStatus() != 2 { setAudioStatus(2) }
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        queue.async {
            guard self.audioCapture === stream else { return }
            self.audioCapture = nil
            self.reportAudioError(error)
        }
    }

    private func reportAudioError(_ error: Error) {
        let failure = error as NSError
        let denied = failure.domain == SCStreamError.errorDomain &&
                     failure.code == SCStreamError.Code.userDeclined.rawValue
        setAudioStatus(denied ? -2 : -1)
        Logger(subsystem: Bundle.main.bundleIdentifier ?? "org.christmastree.merry.template",
               category: "Recording").error("System audio capture failed: \(failure.domain, privacy: .public) (\(failure.code))")
    }

    private func stopSystemAudio() {
        audioSession = nil
        if let capture = audioCapture {
            audioCapture = nil
            Task {
                try? await capture.stopCapture()
            }
        }
    }

    func currentStatus() -> Int32 {
        lock.lock()
        defer { lock.unlock() }
        return status
    }

    private func setStatus(_ value: Int32) {
        lock.lock()
        status = value
        lock.unlock()
    }

    func start(_ url: URL, _ width: Int, _ height: Int) -> Int32 {
        guard width > 0, height > 0, width % 2 == 0, height % 2 == 0 else { return -1 }
        return queue.sync {
            guard writer == nil, finishing == nil else { return Int32(-1) }
            do {
                let writer = try AVAssetWriter(outputURL: url, fileType: .mp4)
                let stream = AVAssetWriterInput(mediaType: .video, outputSettings: [
                    AVVideoCodecKey: AVVideoCodecType.h264,
                    AVVideoWidthKey: width, AVVideoHeightKey: height,
                    AVVideoCompressionPropertiesKey: [
                        AVVideoAverageBitRateKey: max(6_000_000, width * height * 6),
                        AVVideoExpectedSourceFrameRateKey: 48,
                    ],
                ])
                stream.expectsMediaDataInRealTime = true
                let frames = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: stream,
                    sourcePixelBufferAttributes: [
                        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
                        kCVPixelBufferWidthKey as String: width,
                        kCVPixelBufferHeightKey as String: height,
                    ])
                guard writer.canAdd(stream) else { setStatus(-1); return -1 }
                writer.add(stream)
                let audio = AVAssetWriterInput(mediaType: .audio, outputSettings: [
                    AVFormatIDKey: kAudioFormatMPEG4AAC,
                    AVSampleRateKey: 48_000,
                    AVNumberOfChannelsKey: 2,
                    AVEncoderBitRateKey: 160_000,
                ])
                audio.expectsMediaDataInRealTime = true
                guard writer.canAdd(audio) else { setStatus(-1); return -1 }
                writer.add(audio)
                guard writer.startWriting() else {
                    logError(writer.error)
                    setStatus(-1)
                    return -1
                }
                writer.startSession(atSourceTime: .zero)
                self.url = url
                self.writer = writer
                self.stream = stream
                self.frames = frames
                self.width = width
                self.height = height
                lastTime = .invalid
                frameCount = 0
                audioInput = audio
                hasWrittenAudio = false
                audioOrigin = CMClockGetTime(CMClockGetHostTimeClock())
                setStatus(1)
                startSystemAudio()
                return 1
            } catch {
                logError(error)
                setStatus(-1)
                return -1
            }
        }
    }

    func append(_ pixels: UnsafeRawPointer, _ w: Int, _ h: Int, _ elapsed: Double) {
        guard w > 0, h > 0, currentStatus() == 1,
              available.wait(timeout: .now()) == .success else { return }
        let copy = Data(bytes: pixels, count: w * h * 4)
        queue.async {
            defer { self.available.signal() }
            guard let writer = self.writer, let stream = self.stream, let frames = self.frames else { return }
            if writer.status == .failed { self.fail(); return }
            guard stream.isReadyForMoreMediaData, let pool = frames.pixelBufferPool else { return }
            let time: CMTime = self.frameCount == 0 ? .zero : CMTime(seconds: elapsed, preferredTimescale: 600)
            guard !self.lastTime.isValid || time > self.lastTime else { return }
            var pixelBuffer: CVPixelBuffer?
            guard CVPixelBufferPoolCreatePixelBuffer(nil, pool, &pixelBuffer) == kCVReturnSuccess,
                  let buffer = pixelBuffer else { return }
            self.fill(buffer, with: copy, sourceWidth: w, sourceHeight: h)
            if frames.append(buffer, withPresentationTime: time) {
                self.lastTime = time
                self.frameCount += 1
            } else if writer.status == .failed {
                self.fail()
            }
        }
    }

    private func fill(_ buffer: CVPixelBuffer, with data: Data, sourceWidth w: Int, sourceHeight h: Int) {
        let scale = min(Double(width) / Double(w), Double(height) / Double(h))
        let fittedWidth = max(1, Int(Double(w) * scale))
        let fittedHeight = max(1, Int(Double(h) * scale))
        let left = (width - fittedWidth) / 2
        let top = (height - fittedHeight) / 2
        CVPixelBufferLockBaseAddress(buffer, [])
        defer { CVPixelBufferUnlockBaseAddress(buffer, []) }
        guard let base = CVPixelBufferGetBaseAddress(buffer) else { return }
        let stride = CVPixelBufferGetBytesPerRow(buffer)
        if fittedWidth < width || fittedHeight < height { memset(base, 0, stride * height) }
        data.withUnsafeBytes { bytes in
            let input = bytes.baseAddress!.assumingMemoryBound(to: UInt32.self)
            for y in 0..<fittedHeight {
                let src = input + (h - 1 - y * h / fittedHeight) * w
                let dst = (base + (y + top) * stride).assumingMemoryBound(to: UInt32.self) + left
                if fittedWidth == w {
                    for x in 0..<fittedWidth { dst[x] = bgra(src[x]) }
                } else {
                    for x in 0..<fittedWidth { dst[x] = bgra(src[x * w / fittedWidth]) }
                }
            }
        }
    }

    private func bgra(_ rgba: UInt32) -> UInt32 {
        0xff000000 | ((rgba & 0x000000ff) << 16) | (rgba & 0x0000ff00) | ((rgba & 0x00ff0000) >> 16)
    }

    private func clear() {
        stopSystemAudio()
        audioInput = nil
        writer = nil
        stream = nil
        frames = nil
        url = nil
    }

    private func fail() {
        logError(writer?.error)
        writer?.cancelWriting()
        if let url { try? FileManager.default.removeItem(at: url) }
        clear()
        setStatus(-1)
    }

    private func logError(_ error: Error?) {
        if let error {
            FileHandle.standardError.write(Data("ChristmasTree recording: \(error)\n".utf8))
        }
    }

    func stop(wait: Bool) {
        if currentStatus() == 1 {
            setStatus(2)
            queue.async { self.finish() }
        }
        if wait {
            let completion = queue.sync { finishing }
            _ = completion?.wait(timeout: .now() + 8)
        }
    }

    private func finish() {
        guard let writer = writer, let stream = stream else { return }
        guard frameCount > 0 else { fail(); return }
        writer.endSession(atSourceTime: lastTime + CMTime(value: 1, timescale: 48))
        stopSystemAudio()
        stream.markAsFinished()
        audioInput?.markAsFinished()
        let completion = DispatchGroup()
        completion.enter()
        finishing = completion
        writer.finishWriting {
            self.queue.async {
                defer { completion.leave() }
                self.finishing = nil
                if writer.status == .completed {
                    if self.currentAudioStatus() != -2 {
                        self.setAudioStatus(self.hasWrittenAudio ? 2 : -1)
                    }
                    self.clear()
                    self.setStatus(3)
                } else {
                    self.fail()
                }
            }
        }
    }
}

@_cdecl("christmas_butterfly_png")
public func butterflyPNG(_ output: UnsafePointer<CChar>) -> Int32 {
    let size = 128
    guard let context = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8,
                                  bytesPerRow: size * 4, space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
    else { return 0 }

    let font = CTFontCreateWithName("Apple Color Emoji" as CFString, 96, nil)
    let line = CTLineCreateWithAttributedString(NSAttributedString(string: "🦋", attributes: [
        NSAttributedString.Key(kCTFontAttributeName as String): font,
    ]))
    let bounds = CTLineGetImageBounds(line, context)
    guard !bounds.isEmpty else { return 0 }
    context.textPosition = CGPoint(x: CGFloat(size) / 2 - bounds.midX,
                                   y: CGFloat(size) / 2 - bounds.midY)
    CTLineDraw(line, context)
    let url = URL(fileURLWithPath: String(cString: output))
    guard let image = context.makeImage(),
          let destination = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil)
    else { return 0 }
    CGImageDestinationAddImage(destination, image, nil)
    return CGImageDestinationFinalize(destination) ? 1 : 0
}

@_cdecl("christmas_photo_png")
public func photoPNG(_ path: UnsafePointer<CChar>, _ output: UnsafePointer<CChar>) -> Int32 {
    let url = URL(fileURLWithPath: String(cString: path))
    let destination = URL(fileURLWithPath: String(cString: output))
    let options = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: 1440,
    ] as CFDictionary
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
          let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options),
          let writer = CGImageDestinationCreateWithURL(destination as CFURL, UTType.png.identifier as CFString, 1, nil)
    else { return 0 }
    CGImageDestinationAddImage(writer, image, nil)
    return CGImageDestinationFinalize(writer) ? 1 : 0
}

private final class GalleryVideo {
    private static let context = CIContext()
    private static let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
    let width: Int
    let height: Int
    let hasAudio: Bool
    private let transform: CGAffineTransform
    private let player: AVPlayer
    private let output: AVPlayerItemVideoOutput
    private var poster: CGImage?
    private var endObservers: [NSObjectProtocol] = []
    private var ended = false

    init?(_ url: URL) {
        let asset = AVURLAsset(url: url)
        guard let track = asset.tracks(withMediaType: .video).first else { return nil }
        let imageGenerator = AVAssetImageGenerator(asset: asset)
        imageGenerator.appliesPreferredTrackTransform = true
        imageGenerator.maximumSize = CGSize(width: 960, height: 960)
        imageGenerator.requestedTimeToleranceBefore = .zero
        imageGenerator.requestedTimeToleranceAfter = CMTime(value: 1, timescale: 2)
        guard let image = try? imageGenerator.copyCGImage(at: .zero, actualTime: nil) else { return nil }
        width = image.width
        height = image.height
        poster = image
        let trackTransform = track.preferredTransform
        // The track rotation is in top-left coordinates. Core Image is bottom-left.
        // The fitted extent below supplies the translation after rotation or mirroring.
        transform = CGAffineTransform(a: trackTransform.a, b: -trackTransform.b,
                                      c: -trackTransform.c, d: trackTransform.d, tx: 0, ty: 0)
        hasAudio = !asset.tracks(withMediaType: .audio).isEmpty

        let item = AVPlayerItem(asset: asset)
        output = AVPlayerItemVideoOutput(pixelBufferAttributes: [
            kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
        ])
        item.add(output)
        player = AVPlayer(playerItem: item)
        player.isMuted = true
        player.actionAtItemEnd = .pause
        for name in [Notification.Name.AVPlayerItemDidPlayToEndTime,
                     .AVPlayerItemFailedToPlayToEndTime] {
            endObservers.append(NotificationCenter.default.addObserver(
                forName: name, object: item, queue: .main
            ) { [weak self] _ in
                self?.ended = true
            })
        }
    }

    func play() { player.play() }

    func setAudible(_ audible: Bool) { player.isMuted = !audible }

    var finished: Bool { ended || player.currentItem?.status == .failed }

    func read(_ destination: UnsafeMutableRawPointer) -> Bool {
        let image: CIImage
        if let firstFrame = poster {
            poster = nil
            image = CIImage(cgImage: firstFrame)
        } else {
            let time = output.itemTime(forHostTime: CACurrentMediaTime())
            guard output.hasNewPixelBuffer(forItemTime: time),
                  let buffer = output.copyPixelBuffer(forItemTime: time, itemTimeForDisplay: nil)
            else { return false }
            image = CIImage(cvPixelBuffer: buffer).transformed(by: transform)
        }
        let extent = image.extent
        let fitted = image.transformed(by: CGAffineTransform(translationX: -extent.minX, y: -extent.minY))
            .transformed(by: CGAffineTransform(scaleX: CGFloat(width) / extent.width,
                                               y: CGFloat(height) / extent.height))
        Self.context.render(fitted, toBitmap: destination, rowBytes: width * 4,
                            bounds: CGRect(x: 0, y: 0, width: width, height: height),
                            format: .RGBA8, colorSpace: Self.colorSpace)
        return true
    }

    deinit {
        for observer in endObservers { NotificationCenter.default.removeObserver(observer) }
        player.pause()
        player.replaceCurrentItem(with: nil)
    }
}

@_cdecl("christmas_video_open")
public func videoOpen(_ path: UnsafePointer<CChar>, _ info: UnsafeMutablePointer<Int32>)
    -> UnsafeMutableRawPointer? {
    let url = URL(fileURLWithPath: String(cString: path))
    guard let video = GalleryVideo(url) else { return nil }
    info[0] = Int32(video.width)
    info[1] = Int32(video.height)
    info[2] = video.hasAudio ? 1 : 0
    return Unmanaged.passRetained(video).toOpaque()
}

@_cdecl("christmas_video_play")
public func videoPlay(_ handle: UnsafeMutableRawPointer) {
    Unmanaged<GalleryVideo>.fromOpaque(handle).takeUnretainedValue().play()
}

@_cdecl("christmas_video_audible")
public func videoAudible(_ handle: UnsafeMutableRawPointer, _ audible: Int32) {
    Unmanaged<GalleryVideo>.fromOpaque(handle).takeUnretainedValue().setAudible(audible != 0)
}

@_cdecl("christmas_video_finished")
public func videoFinished(_ handle: UnsafeMutableRawPointer) -> Int32 {
    Unmanaged<GalleryVideo>.fromOpaque(handle).takeUnretainedValue().finished ? 1 : 0
}

@_cdecl("christmas_video_read")
public func videoRead(_ handle: UnsafeMutableRawPointer, _ destination: UnsafeMutableRawPointer) -> Int32 {
    Unmanaged<GalleryVideo>.fromOpaque(handle).takeUnretainedValue().read(destination) ? 1 : 0
}

@_cdecl("christmas_video_close")
public func videoClose(_ handle: UnsafeMutableRawPointer) {
    Unmanaged<GalleryVideo>.fromOpaque(handle).release()
}

private let camera = CutoutCamera()
private let recording = WindowRecording()

@_cdecl("christmas_camera_set")
public func cameraSet(_ enabled: Int32) { camera.setEnabled(enabled != 0) }

@_cdecl("christmas_camera_set_background")
public func cameraSetBackground(_ enabled: Int32) { camera.setBackground(enabled != 0) }

@_cdecl("christmas_camera_status")
public func cameraStatus() -> Int32 { camera.currentStatus() }

@_cdecl("christmas_camera_read")
public func cameraRead(_ output: UnsafeMutableRawPointer, _ revision: Int32) -> Int32 {
    camera.copyFrame(output, revision)
}

@_cdecl("christmas_record_start")
public func recordStart(_ path: UnsafePointer<CChar>, _ w: Int32, _ h: Int32) -> Int32 {
    recording.start(URL(fileURLWithPath: String(cString: path)), Int(w), Int(h))
}

@_cdecl("christmas_record_status")
public func recordStatus() -> Int32 { recording.currentStatus() }

@_cdecl("christmas_record_audio_status")
public func recordAudioStatus() -> Int32 { recording.currentAudioStatus() }

@_cdecl("christmas_record_frame")
public func recordFrame(_ pixels: UnsafeRawPointer, _ w: Int32, _ h: Int32, _ elapsed: Double) {
    recording.append(pixels, Int(w), Int(h), elapsed)
}

@_cdecl("christmas_record_stop")
public func recordStop(_ wait: Int32) { recording.stop(wait: wait != 0) }
