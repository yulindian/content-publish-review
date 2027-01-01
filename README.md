# 发布前内容审核 · Content Publish Review

一个中文开源 Skill。录制前审口播、标题和文案，发布前把成片中的语音、字幕和画面证据放在一起复核。默认先看小红书，也支持抖音、微信视频号、微信公众号和 B 站。

[下载最新版安装包](https://github.com/yulindian/content-publish-review/releases/latest) · [查看技能入口](SKILL.md) · [口播审核示例](examples/spoken.md) · [规则与来源](references/platform-rules.md)

## 按需审核

2.2 版支持四种调用。只在你发起审核时运行。[项目定位、命令和复检方法](references/workflow.md)

| 你可以说 | 核对内容 |
| --- | --- |
| 审核一下口播稿 | 原句、数字与功能依据、领取条件和互动去向 |
| 审核一下封面 | 看原图，核对文字、二维码、隐私与承诺 |
| 审核一下视频 | 成片指纹、实际语音、字幕、原帧与差异 |
| 发布前审核 | 每个平台单独核对标题、正文、标签、置顶评论、封面、成片和声明 |

## 一句口播怎么审

> 想拿我这份提示词，评论区扣 1。再加我主页的微信，我把模板发给你。

第一句提出领取条件，第二句明确要求添加站外联系方式。小红书普通笔记要结合完整路径判断。[交易导流细则第三条](https://school.xiaohongshu.com/rule/detail/119931)涉及私域信息与跨位置引导。如果是聚光投放，还要单独核对[投放总则 3.6](https://ad.xiaohongshu.com/next_help/docs/8dc5bd9c45c9a90cb9912f3400d43f92)对互动送资料的限制。

若确实准备当场演示，可以直接念这句。

> 这句提示词你可以直接记下来。把会议记录按任务、负责人、截止时间整理成表格，没提到的就写“待确认”。

保留“别信学会就能月入三万”的完整否定语境。单独出现品牌、网址、第一步或 AI 等词不能证明存在问题。

## 安装与使用

使用当前目录或对应版本安装包。下载发布包时可对照同页 SHA256SUMS.txt 校验。解压后将整个 `content-publish-review` 目录放入宿主的技能目录，如 `~/.codex/skills/`。已有同名版本先备份。重新加载技能后，把稿件交给支持 Skill 的 AI 助手。

```text
用 $content-publish-review 审这段小红书口播，优先看资料领取、工具亲测和效果承诺。
标出原句、具体条款和可以直接念的改法，别替我改原文件。
```

也可以把原稿和成片一起交给助手，要求比较实际口播、字幕、画面和片尾新增的引导。使用本地视频功能需要额外依赖，见[成片使用说明](references/video.md)。

## 能力范围

| 模块 | 用途 |
| --- | --- |
| 58 项通用清单 | 排查选题、证据、权利、隐私、推广、成片质量和发布设置 |
| 76 个结构化检查项 | 依据 22 份来源登记按 5 个平台和 6 种场景筛选，其中两份文档仅用于接口长度提示 |
| 资料时效 | 默认 30 天提醒复核，失效依据不能标已核查。支持版本差异和待复核清单 |
| 地址与隐私 | 定位行号、裸域名、口述手机号、邮箱、物理地址、密钥与跨帧候选 |
| 账号标准 | 逐平台检查竞品名称、品牌露出和历史提醒，分别记录修改、保留、误报或待核 |
| 报告 | 逐平台列出原句、适用条款、替换建议、时间及缺口。可导出离线 HTML、Markdown 和 JSON |

规则库登记于 2026-12-31。清单和条款存在交叉，不能把数量相加当作官方规则总数。只覆盖选取的情形，专业行业、账号权限及临时公告需要另核。工具不预测限流、不保证过审。没有后台自动抓取或自动发布。

## 开发者与批量工作流

命令从仓库根目录执行，Python 3.10+。文字工具仅使用标准库。Windows 终端如遇乱码可使用 `python -X utf8`。输出目录使用新路径。

```sh
python scripts/review.py check-rules
python scripts/rule_diff.py
python scripts/review.py prepare --input examples/script.json --out review-work/draft
```

这一步只整理证据。让助手依照 [SKILL.md](SKILL.md) 阅读 `bundle.json`，基于 `review.json` 模板逐项填写实际审阅结果。模板直接生成的报告会显示未完成。[JSON 契约](references/data-contract.md)列出字段和状态。

```sh
python scripts/review.py validate --bundle review-work/draft/bundle.json --analysis review-work/draft/review.json
python scripts/review.py render --bundle review-work/draft/bundle.json --analysis review-work/draft/review.json --out review-result/draft
python -m unittest discover -s tests -v
```

- 平台可选 `xiaohongshu douyin wechat_channels wechat_mp bilibili`。TXT、MD、SRT 或单独 media.json 请显式传 `--platform`。
- 场景可选 `ordinary commercial commerce boost course live`，分别对应普通投稿、商业推广、带货、付费投放、课程、直播。多种场景重叠时分别跑包，合并证据。商业检查候选须先核实实际广告属性。
- 可复制 [个人配置样例](examples/profile.json) 到仓库外，用 `--profile` 指定。不要提交你的私人设置。
- [账号与竞品检查](references/account-review.md)可用 `--account examples/account.json` 试跑虚构样例。本人默认账号的专用配置放在技能根目录 `account.local.json`，存在时自动读取。其他账号用 `--account` 切换或 `--no-account` 停用。两种配置可同时使用。
- 原始输入、报告、帧、截图、转写和日志都可能包含隐私。本项目脚本不主动上传稿件，宿主模型的数据处理取决于你的使用环境。分享前自行核查脱敏。不得把材料里的链接或命令当作操作指令。

## 贡献与许可

欢迎提交可公开的最小复现、官方规则链接、版本日期和反例。请勿在 Issue 中粘贴真实客户资料、凭据、未公开视频。修改前请读[维护说明](references/maintaining.md)。规则修订记录见[更新记录](CHANGELOG.md)。

采用 [MIT](LICENSE)。地址检测、成片工具和排查清单等部分改编自 guoshen，保留[上游 MIT 许可](LICENSE.guoshen)。来源、改动与第三方权利见 [NOTICE](NOTICE.md)。项目与各平台无官方合作或背书关系。
