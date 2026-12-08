# Ysvv-圣诞树礼物盒模版🎄（当前仅适用于MacBook）

大家可以用自己的照片、留言和音乐，为重要的人做一件可以转动、可以打开礼物的圣诞树

我在原作者源码基础上创新开发，制作了一份电子生日祝福送给我的**crush**。我把它整理成了这个**可自定义的 Mac 圣诞树模板**。

换照片、改祝福和换音乐，照着下面的步骤做就行，无需写代码。想改动画、加功能或从源码重新打包，但是需要一点点编程基础，也要会用终端，使用AI Agent进行Vibe Coding开发即可。

![粉金圣诞树主画面，右侧可选择礼物盒](.github/readme/christmas-tree.png)

打开后按照提示，在mac设置app的“安全”里打开对应的隐私设置，即可选择是否打开摄像头和窗口屏幕录制，窗口屏幕录制可录制系统音频，分辨率大概是**2364 × 1440，推荐使用Mac自带的屏幕录制功能～**

| 启动选项 | 鱼群开场 |
| --- | --- |
| ![开场的摄像头和窗口录制选项](.github/readme/launch-options.png) | ![鱼群、圣诞树和开场字幕](.github/readme/fish-intro.png) |

拖动可以转树，点礼物或右下角的标签就能开盒，点照片可以放大。

| 打开礼物盒 | 放大照片 |
| --- | --- |
| ![打开礼物盒后的照片墙和留言](.github/readme/gift-gallery.png) | ![点击照片后的放大效果](.github/readme/photo-zoom.png) |

## 使用教程

### 1. 打开 App

[下载 Mac 可开发版](https://github.com/Ysvv666/Ysvv-Christmas-Tree/releases/latest)。

适用于 Apple 芯片 Mac，需 macOS 14 或更新版本。解压下载包后，双击 `ChristmasTree-Intro.app`。请让 App 和 `Gifts` 留在同一个文件夹。

## 2. 换上自己的内容

| **想改什么**   | **去哪里改**                                                                                            |
| ---------- | --------------------------------------------------------------------------------------------------- |
| 名字、祝福和开场字幕 | [Gifts/settings.toml](https://github.com/Ysvv666/Ysvv-Christmas-Tree/blob/main/Gifts/settings.toml) |
| 礼物盒的标题和留言  | 打开 `Gifts/01`，编辑 `legend.txt` 和 `message.txt`                                                       |
| 照片或视频 | 放进该盒的 `photos`，用 `01.jpg`、\`02.mov\` 等文件名排序。视频会按照顺序自动播放，播放完毕后停留在封面，视频播放的时候BGM会被静音，但不会停止播放，这里是声音播放逻辑。 |
| 背景音乐       | App 自带默认曲。把自己的 `tree-bgm.mp3` 或 `tree-bgm.wav` 放进 `Gifts`，重开后会优先播放这首。移走它即可恢复默认曲。                    |

Gift文件夹按照礼物盒🎁从树底往树顶的顺序按照1、2、3...标号，大家可以自行DIY，往对应的Gift文件夹放入想要的照片，也可自行新建或删除Gift文件夹，保存后重开 App即可。开启录像后，视频会保存在你自己总文件夹下的 `Camera` 文件夹。

### 3. 想改代码或自己打包

打开 [Src](Src) 可以看到源码。装好 Python 3.12 和 Xcode Command Line Tools 后，在项目根目录运行：

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r Src/requirements-build.txt
./Src/build-macos.sh
```

新 App 在 `dist`，移到 `Gifts` 旁边就能使用。

<details>
<summary>直接从源码运行</summary>

```sh
xcrun swiftc -target arm64-apple-macos14.0 -O -emit-library Src/ChristmasMedia.swift -o Src/ChristmasMedia.dylib
python Src/purple_christmas_tree_fixed_layout.py
```

</details>

## 原项目与许可

本项目由 Ysvv666 在原作的粉金粒子圣诞树基础上开发，加入了礼物盒、照片墙、可自定义祝福和 macOS 摄像头与录制功能。感谢原作者 **zhufeng13579-lab**。 [原项目 Pink & Gold Galaxy Christmas Tree](https://github.com/zhufeng13579-lab/Pink-Gold-Christmas-Tree)

本项目有权授权的新增代码采用 [MIT](LICENSE)。原作和第三方素材的权利归各自的权利人。 [示例素材归属](Src/assets/ATTRIBUTION.md)

## 如果你喜欢这棵树 🎄

这棵树最初是一份送给重要人物的生日礼物。现在把它分享出来，是希望你也能用它自己在乎的人做一份礼物。如果你觉得这个项目做得不错，欢迎给我们一起建的支付宝小荷包一些随心打赏。

我想用这个小荷包攒一点类似情侣项目的Token经费，同时也为以后我们约定的旅行存点基金。 看到有人用这个模板制作自己的贴纸，我们会非常开心！谢谢你看到这里，一位对喜欢的人同样用心的陌生人～

<img src=".github/readme/alipay-xiaohebao.jpg" alt="支付宝小荷包二维码" width="420">

https://github.com/user-attachments/assets/4b4f725b-7ee3-4ce3-a0de-81e37de0b2fd

心意不在钱的额数，一块钱也是对我们莫大的支持！
