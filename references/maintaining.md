# 维护、扩展与分发

## 包结构

SKILL.md是Agent入口，README给使用者；references给方法、契约和覆盖说明；resources存规则／来源；scripts存无网络本地工具；examples是虚构示例；tests验证工程行为。运行输出留用户项目，不进入分发包。

## 更新来源和规则

先读source-policy.md。新增来源使用稳定ID，记录官方URL、publisher、取得范围、核验方法、last_verified_at及实际可知的发布／生效日；未知日期留null。拿到动态外壳、登录入口或转载不能标verified。用短摘要与章节，不打包无授权全文。

规则记录适用平台、场景、source_ids、状态、审核问题和反例。只有适用条款得到核验后才active；待补资料保留pending。场景／平台边界与原文核对，不把商业规则外推普通讨论，不把一个平台通知外推全平台。

更改注册表后更新version，运行check-rules与全套测试，并重新prepare受影响的稿件。默认30天复核周期是本地维护设置，不能等同官方有效期；过期时重新核实，不只修改日期或调大天数。

## 增加平台或个人标准

在现有平台添加规则主要修改两个JSON及覆盖说明。新增平台还需同步scripts/review_core.py的平台枚举、report_renderer.py显示名、数据契约和测试，不声称只加一个文件即可自动支持。

用户额外标准可在本次notes说明，并在发现项用personal标记；不必把个人偏好写进通用平台规则。用 --profile 传入用户配置，公开包仅留虚构示例。

## 验证与发布

运行`python -m unittest discover -s tests -v`。另外检查自然语言用法是否能让Agent正确区分内容问题、资料缺口和编辑意见。用虚构材料演示完整prepare→Agent分析→validate→render，检查手机阅读、离线打开、来源状态与原句位置。

独立发布目录保留LICENSE、NOTICE、SKILL、文档、脚本、规则、例子与测试；排除__pycache__、运行目录、真实稿件、Cookie、凭据、日志和私有资料。ZIP保留顶层content-publish-review文件夹，附SHA256校验值。官方条文不因本项目MIT而获得新的许可。

版本遵循主／次／修订：破坏输入／报告契约变更升主版；兼容新增能力升次版；修复和资料登记升修订或规则版本。不要把软件版本与规则核验日期混为一谈。

## 反馈与错误处理

报告问题时提供工具版本、规则版本、平台／场景／入口、匿名最小输入、预期与实际结果。公开Issue不贴原片、真实凭据或私人账号。遇到误判记录反例和适用范围，先复核官方依据再改规则；不得按单例“通过／拒审”自动创造新禁令。

本版CLI无参数只显示帮助，所有输出需显式目录，遇同名拒绝覆盖；Windows 硬链接权限受限时使用不覆盖的同目录重命名，其余环境需要支持硬链接。import本身不生成审核产物。本地视频工具见 video.md。没有云转写或自动来源刷新。更新前将两个注册表存入 resources/history/版本号，执行 python scripts/rule_diff.py --before 旧目录 --after resources，核对变更和删除项。

发布前逐个检查 package-manifest.json 中的路径和 SHA-256，保留 LICENSE.guoshen。使用 python scripts/package_release.py --out ../dist 构建，指定新目录。只分发清单内文件。
