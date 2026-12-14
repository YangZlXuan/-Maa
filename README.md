# 杖剑助手

开发接手、故障排查和食材续扫说明见[项目交接文档](HANDOFF.md)。

## 多开管理

1. 在 MuMu 多开器中启动各个实例，把《杖剑传说》留在各自的安卓前台。每台都使用 **540×960 竖屏**，Windows 下可以最小化。
2. 双击 [启动多开助手.cmd](启动多开助手.cmd)，或在项目目录执行 `uv run multi.py`。打开[多开管理](http://127.0.0.1:17634/)后，核对每张卡片上的 MuMu 编号、设备名和 ADB 地址。设备名取自 MuMu，程序不会核验游戏昵称。
3. 已运行的单开助手会保留原任务和进度。其他实例点 **接入设备** 后开始检测并守候星光史莱姆。新增实例时点 **重新发现设备**。
4. 在各自卡片选择领奖、每周大矿、每日食材或金矿托管，单独启动或点 **全部启动**。批量操作只启动已接入、已配置且满足条件的空闲设备。涉及委托或金矿时会列出可能消耗的资源。刷新页面会清空尚未启动的选择。
5. **详情与日志** 打开该台的完整控制台。单独停止只影响该台。**全部停止** 先列出要停止的任务，其中包括已接入的原单开任务。食材任务停止后，从页面再次启动会从头扫描。

关闭浏览器标签不会停任务。退出多开服务会结束它启动的子进程，原先独立启动的单开服务仍会运行。请先停止需要结束的任务，游戏内托管可能继续。

| 本机入口 | 用途 | 诊断日志与食材记录 |
| --- | --- | --- |
| [17634](http://127.0.0.1:17634/) | 多开管理 | 从每台的详情页下载 |
| [17635](http://127.0.0.1:17635/) | MuMu 0，沿用单开入口 | `logs/` |
| [17636](http://127.0.0.1:17636/) | MuMu 1 | `logs/mumu-1/` |

## 单开与领奖

在 MuMu 打开《杖剑传说》。双击 **启动助手.cmd** 打开[本机控制台](http://127.0.0.1:17635/)，也可以在项目目录运行 `uv run app.py`。首次运行时 uv 会安装依赖。助手启动后自动守候星光史莱姆。自动领奖前请回到家园并关闭弹窗。

1. 右上角显示“MuMu 已连接”后，勾选要执行的任务。点击连接状态可以重新检测。
2. 点击“开始执行”。助手按日常、周常、委托、成就的顺序检查所选页签，完成一轮后返回家园。MuMu 可以最小化。
3. “已完成任务”统计检查完的页签，“领取与提交”统计实际确认的奖励与委托数量。

## 委托卷轴

勾选“委托任务”后，在下方选择卷轴使用范围。提交时优先使用免费次数。关闭委托或在空闲时刷新页面会恢复“不用卷轴”。

| 选项 | 执行范围 |
| --- | --- |
| 不用卷轴（默认） | 用免费次数提交材料或击杀数已达标的委托，不启动托管。 |
| 仅重金悬赏 | 只为带重金悬赏标记的委托合成、采集、打怪或使用卷轴，已达标的普通委托仍可免费提交。 |
| 全部委托 | 普通委托和重金悬赏都允许合成、采集、打怪或使用卷轴。 |

选择允许用卷轴的范围后，每单优先使用免费次数，用完后每单消耗 1 张卷轴。在所选范围内，助手按委托类型处理。

- **收集**优先提交背包里的成品。成品不足时，游戏若提示自动合成，助手会用背包材料一键合成并提交。无法合成时，根据游戏的探索提示进入地图托管采集。全程不购买材料。
- **消灭、清理**会前往地图，按游戏默认击杀数量托管。

地图托管会消耗体力，采集的实际消耗可能高于游戏预估。达标后助手会回家园重新核对委托，再提交。遇到无法识别的合成或探索提示时，助手会停止并保留画面。

## 每日采集食材

先停止其他任务，在“运行概览”点 **每日采集食材**，选择 **伊格尼斯**，设置 **循环次数** 后点 **开始采集**。[循环次数设置](output/playwright/food-loops.png)默认为 1 轮，可填 1 至 999 的整数。多开时可在各设备卡片上独立设置。请先解锁伊格尼斯，支持从家园、世界、地图或助手支持的聊天频道进入。

每轮从路线起点开始扫描，上一轮结束后立即开始下一轮。运行概览显示当前轮次、本轮已扫描视野和累计采集次数。已达采集上限的食材在本次任务中持续跳过，三种都达到上限时提前结束。手动停止或报错会取消剩余轮次。

助手从世界进入伊格尼斯，用实测的[地图总览](resource/ignis.png)定位视野。地图地形范围约为 X 10–333、Y 10–188。助手在浅色可通行区域及边缘逐行往返，横向约 4 格、纵向 5 格，换行和采集后重新校准。右上显示的是人物坐标，拖动视野时它不会跟着变。

地图上的冰块和红花在发现提示中分别显示为“冰冻海虾”和“火龙果”，蓝花沿用原名。实际掉落按奖励飘字记录，区分“火龙果”和“多汁火龙果”。MaaFramework 的绿色掩码会忽略模板中的背景。遇到星光史莱姆时优先处理奇遇。误点建筑打开“传送”面板时，助手会点外部空白处取消并继续下一处。遇到未知弹窗或无法定位时会停止。个别被遮挡的视野可能跳过，扫描一轮无法保证采满每日额度。

只有读到采集奖励才计数。运行日志显示采集时间，最近一次时间也会显示在食材卡片上。本地采集记录 `logs/food.csv` 按本机时间保存日期、地图、食材外观、识别到的掉落和人物坐标。坐标被挡时对应两列留空。体力采金矿和聊天大矿监视需要单独启动。

## 采集金矿

在家园、地图或界域、公会、私聊界面，点击控制台的 **采集金矿**。如果正在监视每周大矿，请先停止监视。每次点击只采一轮，使用本轮开始时的可用体力，每次 5 点。体力不足 5 点时不启动。助手不会购买罗拉、补充体力、使用委托卷轴或分享矿石。

助手从家园的罗拉加号进入，只点“购买罗拉”窗口上方的物品图标，选择“伊格尼斯金矿挖掘”。进入地图后通过齿轮选择最大次数，核对金矿图标、次数和预计体力消耗后才开始托管。金矿进度根据体力变化估算，只统计普通采集。战后托管中断或本轮采完时，助手还会寻找同屏有倒计时、采集条满格的大金矿，避免打断普通托管。

## 星光史莱姆奇遇

助手连接游戏后自动守候，横幅会显示当前状态。手动打怪、采矿、委托托管和采集大矿时，助手会优先点击地图上可攻击的彩色史莱姆，跳过带灰色禁止标记的目标。如果停在备战画面，助手会核对星光史莱姆后点击“开始战斗”，识别并关闭奇遇奖励页，再确认回到地图。奇遇不计入采集或委托次数。

战后，助手观察原任务进度 3 秒。游戏已自行继续就等待完成。确认任务未完成且进度停滞时，委托打怪和材料采集按原目标的默认剩余数量恢复，金矿最多恢复本轮剩余次数。每周大矿会按战后的画面重新定位尚未确认采完的矿石。手动开启的托管没有交给助手的目标次数，助手只处理奇遇，不会代你重新发起耗体力的操作。

委托进度达标或识别到大矿采集奖励后，助手会留在地图多观察 3 秒。请保持游戏在 MuMu 内的前台，聊天、弹窗等遮住地图时无法识别奇遇。单独守候不会主动打普通怪或发起采矿。若显示守候暂停，请检查模拟器和游戏画面后点击右上角重新检测。

## 每周采集大矿

在家园、地图或聊天界面，先在控制台“运行概览”中选择频道，再打开 **每周采集大矿** 开关。可以最小化 MuMu，请保持游戏在模拟器前台，避免手动切换频道或翻动聊天记录。关闭开关或点击“停止监视”可随时结束。

助手常驻界域。仅在底部出现“新消息”提示或最后一条消息的头像、气泡被截断时，才向下翻到最新消息。进入频道、从采矿或其他频道返回时也按画面判断。新消息已自动完整显示时保持不动。

公会和私聊默认都勾选，可单独取消。开启后每 60 秒依次检查已勾选的公会、私聊，再回到界域并更新“上次巡查”时间。两项都取消时只监视界域。想调整频道时，先停止监视再重新选择。

公会和私聊每轮各优先处理一条可用分享。私聊检查当前会话和顶部可见的其他已打开会话，不打开联系人列表，不发送消息。切换频道可能使未读消息变为已读。

助手查找其他玩家分享的大铁矿、大金矿和大砂矿。只点绿色矿石链接，忽略自己的分享、灰色旧矿和组队邀请。确认前往后，助手会优先处理彩色史莱姆，寻找有倒计时和采集次数条的大矿。目标在视野外时会点击屏幕边缘的矿石指引。正在采集时会等本次处理结束再切换频道。若矿已耗尽或没找到目标，助手会继续检查剩余频道，不会对普通矿启动托管。

“点击分享”只统计本次监视中点击过的链接。矿石可能在途中被采走。[官方维护公告](https://www.taptap.cn/moment/762731378201591966)公布的每周上限为 50 次，以游戏实际提示为准。助手使用本机 Windows 中文文字识别读取游戏提示，识别到周上限时停止。遇到未知确认框会停止并保留画面。

## 中断恢复和诊断

界域、公会或私聊没有及时打开时，助手会重新截图定位并从界域继续监视。只有 MuMu 连接、截图或输入通道报错时才重新建立连接。每次故障最多恢复 3 次，分别等待 2、5、10 秒。控制台显示当前进度，点击“停止恢复”可立即取消等待。自动恢复保留本轮的大矿点击数、运行时长和频道选择，恢复后重新开始每分钟巡查。

星光史莱姆守候断连后也会自动重连。前台切换到其他安卓应用、分辨率不符或恢复次数用完时，需要手动检查。助手不会自动确认未知弹窗，也不会重新执行中断的领奖、合成、提交或卷轴操作。

点击“运行日志”右侧的下载图标可获取当前诊断日志。文件保存在 `logs/diagnostics.log`，每份约 2 MiB，另保留两份历史文件。记录包含时间、设备、执行步骤、频道识别状态、错误位置和恢复结果，不保存聊天正文或截图。清空控制台日志不会删除诊断文件。

## 停止与后台运行

任务运行时请勿手动操作同一个模拟器。关闭浏览器标签不会停止任务。点击“停止执行”“停止采集”或“停止监视”仅停止对应脚本，已开启的游戏内托管仍可能继续，史莱姆自动守候也会继续。关闭助手启动窗口即可退出本地服务并停止守候。

本项目适配当前 MuMu 实例的 540 × 960 竖屏画面。ADB 路径和设备地址在 `check_mumu.py` 中。原命令行入口 `uv run claim_rewards.py` 仍会执行全部四项。第三方自动化可能带来游戏账号风险。

<details>
<summary>界面插画与生成提示词</summary>

横幅位于 [web/adventure.png](web/adventure.png)，由内置 image_gen 工具生成。任务图标为本地 SVG。

> Use case: illustration-story. A high-end hand painted 2D JRPG key visual for a very WIDE horizontal panoramic PC app header. Landscape format, aspect 3:1 or wider, full bleed edge to edge, NO text or UI. A sun-drenched lush green fantasy valley nestled between rolling forested jade hills beneath turquoise blue sky and white fluffy clouds, a charming distant white stone castle town with a cluster of pointed orange roofs and towers at 62% across the landscape. In the near foreground at 81% across the banner, a SINGLE very charming little orange fox traveler mascot seen in three-quarter back view, soft russet ears with black tips, fluffy curled white-tipped tail, billowing dark forest green hooded cloak and detailed chestnut leather hiking backpack with little rolled-up pale parchment map lashed on top, sitting on a grassy ledge among yellow flowers, gazing left at the town. Its big ears, head, backpack and tail clearly visible in silhouette against the bright valley. Branches and foreground leaves frame the edges. LEFTMOST 40 PERCENT IS VERY DARK FOREST GREEN shadowy woodland, quiet negative space for overlay copy that will be added later. The scene brightens towards the center with a lovely soft transition. Very important: the final use is an ultrawide 5:1 horizontal strip so fit all important visual features INCLUDING the fox's ears and lower body and castle towers WITHIN THE MIDDLE 50 PERCENT OF THE IMAGE HEIGHT, leave lots of extra sky and grass for cropping. The fox should occupy about 17% of full image width, centered vertically. Crisply inked, beautiful anime-style hand-drawn watercolor and gouache background, stylized flattened shapes, sharp details, rich ambient occlusion, atmospheric depth, vibrant sunlit yellow greens, warm late morning light. Original setting and original character. No lettering, no typography, no icon, no watermark, no interface, no logos, no other characters, no border, no 3D render.

</details>
