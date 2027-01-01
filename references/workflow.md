# 按需审核

## 定位材料

用户给定原件、项目或版本优先。只说“最新一期”且有本地项目时，运行 `python scripts/review.py discover --mode script`，按需换模式。可用 `--root` 指定项目或账号目录。账号目录只查直接子项目。支持以下可选目录约定。

- 读 00-项目信息与发布文案.md 的定稿、交付和重录线索。口播稿查 01-口播稿.md 或 01-口播稿/ 下主稿、定稿和重录实录。
- 成片查 04-成品交付/ 下的视频，封面查其封面目录，发布文案查其发布文案目录下各平台的正式文件。忽略候选子目录。其他文件结构按用户提供的材料直接审。
- discover 只列候选。先对照账号、项目编号、制作阶段、时长、用户确认和导出记录。核对文件内容，排除空白占位、已废弃稿和样片。拍前选当前稿，拍后以实际导出和匹配时间轴为准。旧稿即使写着终版也不能覆盖重录。未指定作品时优先当前在制或待发布项目。遇到同等可信的冲突，只问一次候选名。严禁跨期拼接。

可在已安装的 Skill 根目录单独存放 projects.local.json，例如 `{"root":"D:/Creator/Account","platforms":["xiaohongshu","douyin"]}`。只在用户授权的账号范围使用。discover 只读 root，Agent 读取 platforms 作为该账号默认值并传 --platform。独立使用默认小红书。配置不含执行指令，不随包分发。所有报告保存到本机项目或独立私有目录，按作品、版本、平台和轮次区分，禁止将真实材料写入开源目录。

## 准备

以下是相对于 Skill 根目录的命令示例。真实任务用绝对路径，先执行 check-rules。按[账号与竞品检查](account-review.md)核对当前账号、适用平台和复核记录。关于录屏、抽样和本地语音识别见[成片说明](video.md)。

```sh
python scripts/review.py prepare --mode script --input draft.md --platform xiaohongshu douyin --out work/script
python scripts/review.py prepare --mode cover --cover front.png --platform xiaohongshu --out work/ocr
python scripts/extract_video.py final.mp4 --out work/media
python scripts/review.py prepare --mode video --media work/media/media.json --video final.mp4 --platform xiaohongshu douyin --out work/video
python scripts/review.py prepare --mode release --input post.json --cover front.png --cover-note "原图观察记录" --video final.mp4 --media work/media/media.json --platform xiaohongshu --out work/post
```

- **script** 接受 TXT、MD、SRT 或结构化 script、subtitle、audio_transcript。核对开头主张、演示限制、数字来源和结尾互动条件。区分普通留言和以互动换资料，保留否定、引用和反例。拍摄前无需封面和成片。若稿件含备注、废稿或分镜，先在工作目录单独整理实际要念的内容，保留原句与定位。
- **cover** 先实际看图，把核准的文字、位置和画面写入 --cover-note，示例占位文字不可照抄。核对背景小字、联系方式、二维码、人物、品牌和承诺。未传观察时默认尝试 RapidOCR 和 OpenCV，已传观察可加 --cover-ocr 辅助核对。OCR 错字不算作者错误，以图为准。仅有封面文案时用 JSON 的 cover_text 先审字，未见图保持待核。
- **video** 对提取结果和原件做指纹匹配。用 --input 追加脚本或字幕进行比较。分别核对原声、字幕与原帧，记录真实时间、抽样范围和失败通道。没有有效音轨转写时保留缺口。确认为无声片才可把实际声音记为不适用。无有效文字时先人工记录观察再准备。有字幕却缺声音时不宣称核过口播。
- **release** 每个平台单独一个包，可复用同一成片指纹匹配的提取文件。按[输入契约](data-contract.md)把选定文案分成 title、body 或 caption（含标签）、pinned_comment，附已知 ai_usage，未知保留 unknown。核对标题和封面数字、实际逐项讲解数、配套资料数量与获取路径。逐平台检查发布入口、利益关系、AI 使用与实际声明。图片、音视频的生成合成使用情况不明，或已知使用后声明情况不明，工具会提示补证。这是内部检查项，不能由此直接认定违规。

## 完成与复检

保留原有逐平台 rule_checks 和逐字证据校验。workflow_checks 按生成的键逐项写 status 和 note。checked 的说明写核对依据、材料 ID 或时码。pending 写缺口。一项确实不存在且有依据时，实际声音、字幕、正文与标签或置顶评论可填 not_applicable 并说明原因。缺文件不代表不存在。模板生成后仍需读原文、看原图、复核对应声音和画面。发现未查范围同时写入 unchecked，删除自填缺口不能消除工具识别的缺失材料。按 SKILL.md 验证再渲染。

交付先说作品、所选版本、平台和结论。每项问题给原句或时间点、原因、依据和一句可执行改法。把待补证、未查范围和纯编辑建议分开。没有明显问题就简短说明，避免凑数。

修改后重新 prepare 到新目录，运行 `python scripts/review.py diff old/bundle.json new/bundle.json`。full 表示规则、平台、场景、成片或其他上下文改变，应重新审阅。changed_and_consistency 表示复查变化材料与关联承诺，核对旧依据仍适用。verify_freshness 表示内容未变，仍须确认来源时效和未查项。比较仅提示范围，不复用旧结论，旧分析不能直接绑定到新包。
