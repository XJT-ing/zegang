# 择岗 · 智能人岗匹配与简历定制系统

**[打开择岗](https://xjt-ing.github.io/zegang/)**　·　[市场与追问实验](https://xjt-ing.github.io/zegang/study.html)　·　[下载离线 HTML](https://raw.githubusercontent.com/XJT-ing/zegang/main/%E6%8B%A9%E5%B2%97.html)　·　[查看二维码](docs/qr.png)

择岗帮助学生判断哪些实习值得申请、哪些项目最能说明自己的贡献，以及应该为每个岗位补充什么。项目源自深圳大学《大数据分析》个人课程设计。

<p align="center"><a href="https://xjt-ing.github.io/zegang/"><img src="docs/qr.png" width="188" alt="扫码打开择岗"></a><br>手机扫码或电脑打开同一网址</p>

## 怎么用

1. **直接搜岗位。** 试试“深圳，本科，机器人感知，每周能去三天”。在细化条件里确认学历、届别、出勤和实习时长。严格筛选排除已知冲突，未明确的要求请回企业原站核实。
2. **用项目定位方向。** 从首页“添加简历或项目经历”或“诊断”里选择文字版 PDF、Word（.docx）或 TXT，也可以直接粘贴或试用虚构经历。逐个项目核对个人行动、仅列出的工具和仍需确认的团队分工。
3. **回答一次，按岗位选用。** 最多选三个岗位，回答共同关注的问题。查看每岗新增的行动证据、排序分、名次和同分情况。没做过的事情可以跳过。
4. **检查并导出。** 逐份编辑项目顺序和内容，确认后导出 DOCX 或 ZIP。在“我的”里收藏岗位、记录投递和跟进日期。

<p align="center"><img width="30%" src="results/release/手机首页.png" alt="按求职意向筛选岗位"> <img width="30%" src="results/release/简历诊断.png" alt="按项目查看方向依据"> <img width="30%" src="results/release/双岗简历.png" alt="一次回答如何影响两个岗位"></p>

**手机和电脑导入**　电脑也可以把文件拖到首页的选择区。浏览器在本地提取正文，单个文件最多 8 MB、4 万字，PDF 最多 15 页。请检查分栏、项目归属和数字，再开始诊断。旧版 `.doc` 请先另存为 `.docx`，纯图片或扫描页请先识别文字。若应用内浏览器打不开文件选择器，可以用系统浏览器打开同一网址。

首次联网打开后，若页脚显示缓存完成，可在同一浏览器断网重开。浏览器清理缓存、无痕窗口和部分内置浏览器会影响离线使用。连接企业原站仍需联网。进入新版本前建议先导出草稿。

**隐私与接续**　公开网页在浏览器内处理简历和问答，不提交给招聘方。主动收藏的岗位与投递进度保存在当前浏览器。换设备时可导出加密接续文件，简历与草稿需另行勾选。文件与接续码请分开保管。没有自动云同步或代投。

## 研究问题与边界

历史招聘行为中学到的匹配规律，如何迁移到缺少真实交互标签的校园岗位？新增一条真实经历，能否让学生更清楚自己适合哪些工作？

| 环节 | 采用的方法 | 如何检查 |
| --- | --- | --- |
| 数据整理 | 公开岗位摘要、来源编号去重、增量更新与撤回、14 天核验期限 | 同编号岗位的字段覆盖率与分层抽查 |
| 模型迁移 | 复用历史 S4 模型的经历与岗位标题、经历与职责两项贡献 | 核对浏览器投影与 Python 参考计算的排序和数值 |
| 可解释推荐 | 分开处理硬约束、工作内容、加分技能和项目行动 | 对照简历原句、条件来源与同分情况 |
| 追问实验 | 固定场景与候选池，比较团队表述、技能清单、单岗采用、双岗采用和撤回 | 比较新增证据、分数变化和名次变化，检查未选岗位分数 |

[2026-12-20 冻结实验](https://xjt-ing.github.io/zegang/study.html)收录深圳 28 家单位的 413 个实习岗位，405 个核对过详情。六个虚构场景中，把一条个人行动用于两个目标岗位时，12 个目标中 10 个上升、1 个持平、1 个下降。起初有 6 个目标与其他候选同分。该实验检验证据如何进入排序，不能推断录用率或真实求职满意度。

岗位为定期核验的样本，可能过期或撤回。实际可见数量随日期变化。缺少书面证据不能说明一个人没有相关能力。投递请以原始招聘页面为准。

## 本地运行和复核

下载仓库后直接打开根目录的 `择岗.html`。用本地 HTTP 服务测试 Pages 版时，只提供 `docs` 目录。

```sh
python -m http.server 8080 --bind 127.0.0.1 --directory docs
```

使用 Python 3.12 和 Node.js 22 或更新版本，下面的检查不需要历史训练表。第一条命令从现有公开页面读取岗位及投影参数，按仓库内的前端源码重建两个入口。

```sh
python -B -m tools.build_portable --from-page
python -B -m unittest discover -s tests -p test_pages.py
node --test tests/diagnosis.test.cjs tests/evidence_journey.test.cjs tests/demo_browser.test.cjs tests/resume_import.test.cjs tests/workbench_flow.test.cjs extension/tests/capture.test.cjs
node tools/study_contributions.cjs --verify
```

手机导入的浏览器集成测试可单独运行。测试环境需有 `python-docx` 和 `playwright-core`，把 `ZEGANG_BROWSER` 指向已安装的 Chromium 或 Edge 可执行文件，运行 `node --test tests/resume_import.test.cjs`。测试使用临时生成的虚构简历，在断网条件下检查导入、拖放、诊断和导出回读。未设置浏览器时只运行基础测试。

网页构建直接校验并内嵌已固定版本的 PDF 组件。升级组件时按 [打包脚本](tools/pack_pdfjs.py) 中的版本和命令重新打包，复核来源、授权声明和 `tools/build_demo.py` 中的摘要后重新测试。GitHub 语言统计排除构建产物和第三方依赖，保留手写界面、算法与测试代码。

上面命令中的实验核验仅用于与[冻结记录](results/release/追问对照.json)同版本的快照。快照更新后可用 `node tools/study_contributions.cjs` 单独查看新结果。

| 路径 | 内容 |
| --- | --- |
| [docs](docs/) | Pages 入口、离线缓存脚本、固定二维码和冻结实验页 |
| [workbench](workbench/) | 浏览器交互、个人贡献识别、推荐、接续、Word 导出和本机服务 |
| [vendor/pdfjs](vendor/pdfjs/) | 随网页分发的 [PDF.js](https://github.com/mozilla/pdf.js) 离线组件及中文字符映射，见[授权声明](vendor/pdfjs/NOTICE.txt) |
| [tools](tools/) | 清洗、EDA、训练与迁移、岗位更新、发布及复现实验脚本 |
| [extension](extension/) | 用户主动选择岗位内容的浏览器扩展原型 |
| [tests](tests/) | 数据处理、前端流程和发布检查 |

仓库提供程序源码、公开岗位摘要、前端推理所需的有限投影参数及部分实验结果。完整训练、历史数据分析、本机研究工作台与其余依赖数据的测试需要另行准备有权使用的数据和模型。个人简历、录屏、原始招聘行为表、完整训练模型和个人评价记录不在仓库内。企业岗位内容与第三方资料的权利归相应权利人所有。

网站从 `main` 分支的 `/docs` 发布。只要项目地址不变，更新网页内容后原二维码仍然有效。
