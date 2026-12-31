"""Standalone Japanese interface pack for FlowBench.

Import this file from the local plugin page. Enable only one language pack
at a time. Disable the pack and restart to fully restore the host language.
User input, protocol identifiers, settings and theme styles are not changed.
"""

from __future__ import annotations

import re
import sys
import weakref


_RESOURCES = [
    ('認可済みの対象を追加：{#0}', '新增授权目标: {#0}', 'Target authorized: {#0}'),
    ('対象の認可を削除：{#0}', '移除授权目标: {#0}', 'Target authorization removed: {#0}'),
    ('認可済みの対象を保存できません：{#0}', '授权目标保存失败: {#0}', 'Failed to save authorized target: {#0}'),
    ('対象の認可の削除を保存できません：{#0}', '授权目标移除保存失败: {#0}', 'Failed to persist target authorization removal: {#0}'),
    ('公開 MQTT リレー（broker.hivemq.com）', '公共 MQTT 中继 (broker.hivemq.com)', 'Public MQTT relay (broker.hivemq.com)'),
    ('{#0}:{#1} に接続できません', '无法连接到 {#0}:{#1}', 'Cannot connect to {#0}:{#1}'),
    ('待ち受けに失敗しました：{#0}', '监听失败: {#0}', 'Listen failed: {#0}'),
    ('参加しました', '已加入', 'Joined'),
    ('公開リレーサーバーに接続中...', '正在连接公共中继服务器...', 'Connecting to public relay server...'),
    ('招待コードが無効、またはルームが満員です', '邀请码无效或已满员', 'Invalid code or room full'),
    ('接続がタイムアウトしました', '连接超时', 'Connection timeout'),
    ('ホストとの接続が切れました', '与主控断开连接', 'Disconnected from host'),
    ('ノード {#0} の接続が切れました', '节点 {#0} 已断开', 'Node {#0} disconnected'),
    ('エラー：paho-mqtt がありません。pip install paho-mqtt を実行してください', '错误：缺少 paho-mqtt 库，请运行 pip install paho-mqtt', 'Error: paho-mqtt missing, run: pip install paho-mqtt'),
    ('リレーの準備完了。招待コード：{#0}（{#1} 経由）', '中继模式已就绪，邀请码 {#0}（通过 {#1}）', 'Relay ready, invite code {#0} (via {#1})'),
    ('リレーへの接続に失敗しました：{#0}', '中继连接失败: {#0}', 'Relay connection failed: {#0}'),
    ('ノード {#0} が参加しました', '节点 {#0} 已加入', 'Node {#0} joined'),
    ('接続に失敗しました：{#0}', '连接失败: {#0}', 'Connection failed: {#0}'),
    ('エラー：paho-mqtt がありません', '错误：缺少 paho-mqtt 库', 'Error: paho-mqtt missing'),
    ('参加しました（リレーモード）', '已加入（中继模式）', 'Joined (relay mode)'),
    ('参加しました（公開リレーモード）', '已加入（公共中继模式）', 'Joined (public relay mode)'),
    ('リレーサーバーとの接続が切れました', '与中继服务器断开连接', 'Disconnected from relay server'),
    ('ルームが満員です', '房间已满', 'Room full'),
    ('招待コードの有効期限が切れました', '邀请码已过期', 'Invite code expired'),
    ('招待コードが無効です', '邀请码无效', 'Invalid invite code'),
    ('参加に失敗しました', '加入失败', 'Join failed'),
    ('参加に失敗しました：{#0}', '加入失败: {#0}', 'Join failed: {#0}'),
    ('ノード {#0} が退出しました', '节点 {#0} 已退出', 'Node {#0} left'),
    ('ホストがルームを閉じました', '主控已关闭房间', 'Host closed the room'),
    ('招待コードが無効、またはルームが満員です', '邀请码无效或房间已满', 'Invalid code or room full'),
    ('接続が拒否されました：{#0}', '连接被拒绝: {#0}', 'Connection rejected: {#0}'),
    ('UPnP ゲートウェイが見つかりません', '未发现 UPnP 网关', 'No UPnP gateway found'),
    ('インポートしましたが読み込めません。プラグインのコードを確認してください', '插件导入但加载失败，请检查插件代码', 'Imported but failed to load; check plugin code'),
    ('プラグインをアンロードしました：{#0}', '插件已卸载：{#0}', 'Plugin unloaded: {#0}'),
    ('プラグインを読み込みました：{#0}', '插件已加载：{#0}', 'Plugin loaded: {#0}'),
    ('元のパスが見つかりません', '源路径不存在', 'Source path not found'),
    ('プラグインのパスが無効です', '无效的插件路径', 'Invalid plugin path'),
    ('プラグインの記録が見つかりません', '插件记录未找到', 'Plugin record not found'),
    ('プラグインをインポートしました：{#0}', '插件已导入：{#0}', 'Plugin imported: {#0}'),
    ('コピーに失敗しました：{#0}', '复制失败：{#0}', 'Copy failed: {#0}'),
    ('プラグインを削除できません：{#0} — {#1}', '插件删除失败：{#0} — {#1}', 'Plugin remove failed: {#0} — {#1}'),
    ('プラグインのメトリクスコールバックに失敗しました：{#0}', '插件指标回调失败: {#0}', 'Plugin metrics callback failed: {#0}'),
    ('フォルダ形式のプラグインには main.py が必要です', '文件夹插件必须包含 main.py', 'Folder plugin must contain main.py'),
    ('.py 形式のプラグインのみ対応しています', '仅支持 .py 插件文件', 'Only .py plugin files supported'),
    ('プラグインの on_test_start に失敗しました：{#0}：{#1}', '插件 on_test_start 回调失败: {#0}: {#1}', 'Plugin on_test_start failed: {#0}: {#1}'),
    ('プラグインの on_test_end に失敗しました：{#0}：{#1}', '插件 on_test_end 回调失败: {#0}: {#1}', 'Plugin on_test_end failed: {#0}: {#1}'),
    ('プラグインの読み込みに失敗しました：{#0} — {#1}', '插件加载失败：{#0} — {#1}', 'Plugin load failed: {#0} — {#1}'),
    ('新しいバージョン {#0} が利用できます', '发现新版本 {#0}', 'New version {#0} available'),
    ('新しいバージョンがあります', '发现新版本', 'Update available'),
    ('新バージョン {#0}', '新版本 {#0}', 'New {#0}'),
    ('リリースノート', '更新说明', 'Release Notes'),
    ('「今すぐ更新」を押すとアプリ内でダウンロードして自動的にインストールし、完了後に FlowBench を再起動します。', '点“立即更新”将在软件内下载并自动安装，完成后自动重新打开 FlowBench。', 'Update now downloads and installs it, then reopens FlowBench automatically.'),
    ('「更新する」を押すとブラウザで GitHub のリリースページを開きます。', '点“去更新”将在浏览器中打开 GitHub 发布页下载安装包。', 'Click Update to open the GitHub Releases page in your browser.'),
    ('現在のバージョンは v{#0} です。GitHub で {#1} が公開されました。\nダウンロードページを開きますか？', '当前版本 v{#0}，GitHub 已发布 {#1}。\n是否前往下载更新？', 'Current version v{#0}; {#1} is now on GitHub.\nOpen the download page?'),
    ('このバージョンをスキップ（再通知しない）', '跳过此版本（不再提示本次更新）', "Skip this version (don't remind me again)"),
    ('更新の自動確認を無効にする', '不再自动检查更新', "Don't check for updates automatically"),
    ('更新する', '去更新', 'Update'),
    ('後で', '稍后再说', 'Later'),
    ('後で', '稍后', 'Later'),
    ('今すぐ更新', '立即更新', 'Update now'),
    ('現在のバージョンは v{#0} です。GitHub で {#1} が公開されました。\n「今すぐ更新」を押すとアプリ内でダウンロードして自動的にインストールし、完了後に FlowBench を再起動します。', '当前版本 v{#0}，GitHub 已发布 {#1}。\n点“立即更新”会在软件内下载并自动安装，完成后自动重新打开 FlowBench。', 'Current version v{#0}; {#1} is now on GitHub.\nUpdate now downloads and installs it, then reopens FlowBench automatically.'),
    ('FlowBench {#0} をダウンロードしています', '正在下载 FlowBench {#0}', 'Downloading FlowBench {#0}'),
    ('ダウンロード完了。インストーラーを起動しています…', '下载完成，正在启动安装程序…', 'Downloaded. Starting the installer…'),
    ('インストーラーを起動できません', '无法启动安装程序', 'Could not start the installer'),
    ('再試行', '重试', 'Retry'),
    ('テストを実行中です', '测试正在进行', 'A test is running'),
    ('今すぐ更新すると実行中のテストが停止します。今すぐ更新しますか？\n「後で」を選ぶとインストーラーは保持され、次回は再ダウンロード不要です。', '现在更新会停止当前测试。要立即更新吗？\n选“稍后”的话，安装包会保留，下次更新不用重新下载。', 'Updating now stops the running test. Update now?\nIf you choose Later, the download is kept for next time.'),
    ('更新の確認に失敗しました', '检查更新失败', 'Update check failed'),
    ('GitHub が一時的にリクエスト数を制限しています。しばらくしてから再試行するか、リリースページを開いてください。', 'GitHub 暂时限制了查询次数，请过一会儿再试，或者打开发布页查看。', 'GitHub is limiting requests for now. Try again later, or open the release page.'),
    ('GitHub に接続できません。ネットワークまたはプロキシの設定を確認してください。', '连不上 GitHub，请检查网络或代理设置。', 'Could not reach GitHub. Check your network or proxy settings.'),
    ('GitHub から予期しない応答がありました。しばらくしてから再試行してください。', 'GitHub 返回了意外的结果，请稍后再试。', 'GitHub sent an unexpected reply. Try again later.'),
    ('GitHub に接続できません：{#0}', '无法连接 GitHub：{#0}', 'Cannot reach GitHub: {#0}'),
    ('最新バージョンです', '已是最新版本', 'Up to date'),
    ('最新バージョン（v{#0}）を使用しています。', '当前版本 v{#0}，与 GitHub 最新版本一致。', 'You are on the latest version (v{#0}).'),
    ('FlowBench リレーサーバーノード\n\nこのノードは公開 MQTT リレーに接続します。ポート 8787 を開く必要はありません。\nWindows：windows フォルダを開き、start-agent.cmd を実行してください。\nLinux：linux フォルダを開き、requirements.txt をインストールして ./start-agent.sh を実行してください。\nノードとローカルの FlowBench の両方から broker.hivemq.com に接続できる必要があります。\n所有している対象、またはテストの許可を得た対象にのみ使用してください。', 'FlowBench 中继服务器节点\n\n此节点通过公共 MQTT 中继连接，不需要开放 8787 控制端口。\nWindows：进入 windows 文件夹，双击 start-agent.cmd。\nLinux：进入 linux 文件夹，安装 requirements.txt 后运行 ./start-agent.sh。\n节点和本地 FlowBench 都必须能访问 broker.hivemq.com。\n只对你拥有或取得书面授权的目标执行测试。', 'FlowBench relay server node\n\nThis node connects through the public MQTT relay; port 8787 stays closed.\nWindows: open the windows folder and run start-agent.cmd.\nLinux: open the linux folder, install requirements.txt, then run ./start-agent.sh.\nBoth the node and local FlowBench must be able to reach broker.hivemq.com.\nUse only targets you own or are authorized to test.'),
    ('FlowBench サーバーノード\n\n1. Windows：windows フォルダを開き、agent.json を FlowBench-Agent.exe と同じ場所に置いて start-agent.cmd を実行してください。\n2. Linux：linux フォルダを開き、requests をインストールして ./start-agent.sh を実行してください。\n3. ノードがオンラインになったら、ローカルの負荷テスト画面で設定し、「サーバーで開始」を押してください。\n4. 所有している対象、またはテストの許可を得た対象にのみ使用してください。', 'FlowBench 服务器节点\n\n1. Windows：进入 windows 文件夹，把 agent.json 与 FlowBench-Agent.exe 放在同一目录，双击 start-agent.cmd。\n2. Linux：进入 linux 文件夹，安装 requests 后运行 ./start-agent.sh。\n3. 节点上线后，在本地压力测试页填写配置，再回到服务器节点页点击启动。\n4. 只对你拥有或取得书面授权的目标执行测试。', 'FlowBench server node\n\n1. Windows: open the windows folder, keep agent.json beside FlowBench-Agent.exe, then run start-agent.cmd.\n2. Linux: open the linux folder, install requests, then run ./start-agent.sh.\n3. After the node is online, configure the Stress Test page locally and click Start on server.\n4. Use only targets you own or are authorized to test.'),
    ('サーバーノードの生成', '生成服务器节点', 'Generate Server Node'),
    ('生成', '生成', 'Generate'),
    ('キャンセル', '取消', 'Cancel'),
    ('ノード情報を入力して生成してください。パッケージは下記の場所に保存されます。', '输入节点信息后点击生成。安装包会自动保存到下面的位置。', 'Enter the node information and generate it. The bundle will be saved to the location below.'),
    ('例：server-hk-01', '例如 server-hk-01', 'For example, server-hk-01'),
    ('公開 IP またはドメイン（ポートは省略可能）', '公网 IP 或域名，可带端口', 'Public IP or domain; port optional'),
    ('公開 MQTT リレー経由で接続します。サーバーからインターネットに接続できれば利用でき、ポート 8787 を開く必要はありません。', '通过公共 MQTT 中继连接，服务器只需能够访问外网，无需开放 8787 控制端口。', 'Connect through the public MQTT relay. The server only needs outbound internet access; port 8787 stays closed.'),
    ('参照…', '浏览…', 'Browse…'),
    ('保存先を選択', '选择保存位置', 'Choose Save Location'),
    ('ZIP パッケージ (*.zip)', 'ZIP 安装包 (*.zip)', 'ZIP Bundle (*.zip)'),
    ('ノードを更新', '刷新节点', 'Refresh agents'),
    ('現在の制御チャネル経由でオンラインのサーバーノードを更新します。', '从当前控制通道刷新在线服务器节点列表。', 'Refresh online server agents through the current control channel.'),
    ('サーバーノードを生成', '生成服务器节点', 'Generate server node'),
    ('既存の Hub、一体型 Hub、または公開 MQTT リレーを選択してください。', '可选择现有 Hub、一体化 Hub 或公共 MQTT 中继。', 'Choose an existing Hub, an all-in-one Hub, or the public MQTT relay.'),
    ('更新してノードを取得してください', '先刷新在线节点', 'Refresh to load agents'),
    ('未接続', '未连接', 'Not connected'),
    ('（接続中のノードなし）', '（暂无节点连接）', '(no nodes connected)'),
    ('サーバーで開始', '在服务器启动', 'Start on server'),
    ('サーバーのテストを停止', '停止服务器任务', 'Stop server job'),
    ('ログをコピー', '复制日志', 'Copy Log'),
    ('クリア', '清空', 'Clear'),
    ('（空）', '（暂无）', '(empty)'),
    ('コピーしました', '已复制', 'Copied'),
    ('ログ {#0} 件をコピーしました', '已复制 {#0} 条日志', 'Copied {#0} log entries'),
    ('サーバーノードの操作に失敗しました', '服务器节点操作失败', 'Server-agent operation failed'),
    ('接続方式', '连接方式', 'Connection'),
    ('直接接続 Hub（自前または既存）', 'Hub 直连（自建或现有 Hub）', 'Direct Hub (self-hosted or existing)'),
    ('公開 MQTT リレー（受信制御ポート不要）', '公共 MQTT 中继（免开放控制端口）', 'Public MQTT relay (no inbound control port)'),
    ('ノード名', '节点名称', 'Node name'),
    ('既存の Hub に新しいノードを追加します：{#0}', '将向现有 Hub 追加节点：{#0}', 'A new node will be added to the existing Hub: {#0}'),
    ('Hub が未設定の場合、HTTPS 制御 Hub とノードを自動生成します。サーバーの TCP 8787 を開いてください。', '未配置 Hub 时会自动生成 HTTPS 控制端和节点，服务器需放行 TCP 8787。', 'Without a configured Hub, an HTTPS control Hub and node are generated automatically; open TCP 8787 on the server.'),
    ('サーバーアドレス', '服务器地址', 'Server address'),
    ('保存先', '保存位置', 'Save location'),
    ('サーバーノード', '服务器节点', 'Server Agents'),
    ('サーバーノードは現在の負荷テスト設定を使用します。生成時に自前の Hub または公開 MQTT リレーを選択してください。', '服务器节点使用压力测试页当前配置；生成节点时可选择自建 Hub 或公共 MQTT 中继。', 'Server nodes use the current Stress Test page configuration; choose a self-hosted Hub or the public MQTT relay when generating a node.'),
    ('ノード制御', '节点控制', 'Agent Control'),
    ('制御 URL', '控制地址', 'Control URL'),
    ('制御トークン', '控制令牌', 'Controller token'),
    ('サーバーノード', '服务器节点', 'Server agent'),
    ('ノードの状態', '节点状态', 'Node Status'),
    ('総リクエスト数', '累计请求', 'Total Requests'),
    ('総成功数', '累计成功', 'Total Success'),
    ('現在の QPS', '实时 QPS', 'Live QPS'),
    ('総送信量', '总发送流量', 'Total Sent Traffic'),
    ('ノードの状態と操作結果', '节点状态和操作结果', 'Agent status and operation results'),
    ('制御 URL と制御トークンを入力してください', '请填写控制地址和控制令牌', 'Enter the control URL and controller token'),
    ('ノード名を入力してください', '请填写节点名称', 'Enter a node name'),
    ('保存先を入力してください', '请填写保存位置', 'Enter a save location'),
    ('サーバーの公開 IP またはドメインを入力してください', '请填写服务器公网 IP 或域名', 'Enter the server public IP or domain'),
    ('サーバーアドレスには IP またはドメインを指定してください', '服务器地址必须是 IP 或域名', 'Server address must be an IP or domain'),
    ('ポートは 1～65535 で指定してください', '端口必须在 1–65535', 'Port must be 1-65535'),
    ('サーバー用のファイルが不足しています。アプリを再ビルドしてください。', '安装包缺少服务端文件，请重新构建主程序。', 'The installed app is missing server payload files; rebuild the main app.'),
    ('FlowBench 一体型サーバーノード\n\n制御 URL：{#0}\n\nWindows：解凍して windows フォルダを開き、管理者として start-all.cmd を実行して TCP 8787 を許可してください。\nLinux：解凍して linux フォルダを開き、chmod +x start-all.sh && ./start-all.sh を実行して TCP 8787 を開いてください。スクリプトは Hub の正常性確認後に Agent を起動します。\n起動後、ローカル画面で「ノードを更新」を押してください。\nZIP と同じ場所に .ca.pem 証明書が生成されます。接続に必要なため保管してください。\nこのパッケージのランダムな自己署名証明書は、ご自身の制御環境専用です。\n所有している対象、またはテストの許可を得た対象にのみ使用してください。', 'FlowBench 一体化服务器节点\n\n控制地址：{#0}\n\nWindows：解压后进入 windows，右键以管理员运行 start-all.cmd，并允许防火墙端口 8787。\nLinux 脚本会等待 Hub 健康检查通过后再启动 Agent。\nLinux：解压后进入 linux，执行 chmod +x start-all.sh && ./start-all.sh，并放行 TCP 8787。\n启动完成后，在本地 GUI 服务器节点页点击刷新节点。\n本地会同时生成 .ca.pem 证书文件；不要删除它，GUI 需要它连接控制端。\n这个包使用随机自签名证书，仅用于你自己的服务器控制面。\n只对你拥有或取得书面授权的目标执行测试。', 'FlowBench all-in-one server node\n\nControl URL: {#0}\n\nWindows: extract, open windows, run start-all.cmd as administrator, and allow TCP 8787.\nLinux: extract, open linux, run chmod +x start-all.sh && ./start-all.sh, and open TCP 8787. The script waits for the Hub health check before starting the Agent.\nAfter it starts, click Refresh agents in the local GUI.\nA .ca.pem certificate is generated beside the ZIP; keep it because the GUI needs it to connect.\nThis package uses a random self-signed certificate for your own control plane only.\nUse only targets you own or are authorized to test.'),
    ('ノード用のファイルが不足しています。アプリを再ビルドしてください。', '安装包缺少 Agent 文件，请重新构建主程序。', 'The installed app is missing agent payload files; rebuild the main app.'),
    ('先に負荷テスト画面の対象アドレスを修正してください', '请先修正压力测试页的目标地址', 'Fix the target address on the Stress Test page first'),
    ('先に負荷テスト画面で対象を設定してください', '请先在压力测试页填写目标', 'Set the target on the Stress Test page first'),
    ('高レートの確認', '高请求速率二次确认', 'High Rate Confirmation'),
    ('サーバーノードは負荷テスト設定を使用し、{#0} に最大 {#1} QPS でテストを行います。\n対象への許可と、このレートへの対応能力を確認してください。', '服务器节点将使用压力测试页配置向 {#0} 发送最高 {#1} QPS。\n请再次确认目标已获授权且能够承受该速率。', 'The server agent will use the Stress page configuration against {#0}, up to {#1} QPS.\nConfirm that the target is authorized and can handle this rate.'),
    ('ヘッダーは JSON オブジェクトで指定してください', '请求头必须是 JSON 对象', 'Headers must be a JSON object'),
    ('先に更新してノードを選択してください', '请先刷新并选择节点', 'Refresh and select an agent first'),
    ('先にノードを選択してください', '请先选择节点', 'Select an agent first'),
    ('ノード {#0} 台を読み込みました', '已加载 {#0} 个节点', 'Loaded {#0} agent(s)'),
    ('ノード一覧を更新しました：{#0} 台。', '已刷新节点列表，共 {#0} 个节点。', 'Agent list refreshed: {#0} agent(s).'),
    ('{#0} 件を選択中', '已选择 {#0} 个', '{#0} selected'),
    (' · {#0}/{#1} 件を表示', ' · 显示 {#0}/{#1}', ' · showing {#0}/{#1}'),
    ('サーバー {#0} 台を選択中…', '已选 {#0} 个服务器…', '{#0} servers selected…'),
    ('ノード {#0} 台を選択中', '已选择 {#0} 个节点', '{#0} agent(s) selected'),
    ('サーバーノード {#0} 台を選択しました。', '已选择 {#0} 个服务器节点。', 'Selected {#0} server agent(s).'),
    ('ノード {#0} の{#1}に失敗しました：{#2}', '节点 {#0} {#1}失败：{#2}', 'Agent {#0} failed to {#1}: {#2}'),
    ('{#0} 台のノードに{#1}コマンドを送信しました。失敗 {#2} 台。', '已向 {#0} 个节点发送{#1}命令，失败 {#2} 个。', 'Sent {#1} command to {#0} agent(s); {#2} failed.'),
    ('成功 {#0} 台、失敗 {#1} 台。', '成功 {#0} 个，失败 {#1} 个。', '{#0} succeeded, {#1} failed.'),
    ('{#0}コマンドを実行できたノードはありません。', '没有节点成功执行{#0}命令。', 'No agent accepted the {#0} command.'),
    ('{#0} 台のノードに{#1}コマンドを送信しました。', '已向 {#0} 个节点发送{#1}命令。', 'Sent the {#1} command to {#0} agent(s).'),
    ('シングルインスタンスサーバーを起動できませんでした：{#0}', '单实例服务器启动失败: {#0}', 'Single-instance server failed to start: {#0}'),
    ('FlowBench を起動しました。', 'FlowBench 启动。', 'FlowBench started.'),
    ('免責事項に同意しました。', '用户已同意免责声明。', 'Disclaimer accepted.'),
    ('免責事項に同意されなかったため終了します。', '用户未同意免责声明，程序退出。', 'Disclaimer not accepted; exiting.'),
    ('ログなし', '暂无日志', 'No log'),
    ('コピーできるログがありません', '当前没有可复制的日志', 'There is no log to copy'),
    ('対象 {#0} が認可されていないため、サーバーテストをブロックしました', '目标 {#0} 未授权，服务器任务已阻止', 'Target {#0} is not authorized; server job blocked'),
    ('{#0} の認可を保存できません：{#1}', '无法保存目标 {#0} 的授权记录：{#1}', 'Could not save authorization for {#0}: {#1}'),
    ('高レートが確認されていないため、サーバーテストを中止しました', '高速率未确认，服务器任务已取消', 'High rate not confirmed; server job cancelled'),
    ('ヘッダーには有効な JSON を指定してください', '请求头须为合法 JSON', 'Headers must be valid JSON'),
    ('オンライン', '在线', 'online'),
    ('オフライン', '离线', 'offline'),
    ('サーバーノードの状態取得が復旧しました。', '服务器节点状态恢复刷新。', 'Server-agent status polling recovered.'),
    ('ノードパッケージを生成しました：{#0}', '节点安装包已生成：{#0}', 'Node bundle generated: {#0}'),
    ('ノードを生成しました', '节点已生成', 'Node generated'),
    ('解凍して、お使いのサーバーに対応するフォルダをコピーしてください。', '解压后把对应目录复制到服务器即可。', 'Extract it and copy the matching folder to the server.'),
    ('送信済み', '已发送', 'Sent'),
    ('制御チャネルにコマンドを送信しました', '命令已发送到控制通道', 'Command sent to the control channel'),
    ('サーバーノードを選択', '选择服务器节点', 'Select Server Agents'),
    ('選択を適用', '应用选择', 'Apply selection'),
    ('すべて選択', '全选', 'Select all'),
    ('タスクを実行するサーバーを選択', '选择要执行任务的服务器', 'Choose servers for this task'),
    ('1 台以上またはすべてのサーバーを選択できます。オフラインのノードもキューに残り、オンラインになると実行されます。', '可以选择一个、多个或全部服务器。离线节点也可以保留在队列中，待上线后执行。', 'Select one, several, or all servers. Offline nodes can stay queued and run when they come online.'),
    ('サーバー一覧を先に更新してください', '请先刷新服务器节点列表', 'Refresh the server list first'),
    ('複数サーバーを選択…', '多选服务器…', 'Select servers…'),
    ('複数サーバーを選択して同じタスクを実行するパネルを開きます。', '打开面板选择多个服务器执行同一个任务。', 'Open a panel to select multiple servers for the same task.'),
    ('パネルを開き、同じタスクを実行するサーバーを検索して 1 台以上選択します。', '打开面板搜索并选择一个或多个服务器执行同一个任务。', 'Open a panel to search and select one or more servers for the same task.'),
    ('名前、ID、ホスト名、状態で検索（例: hk online）', '搜索名称、ID、主机名或状态（如 hk 在线）', 'Search name, ID, hostname or status (e.g. hk online)'),
    ('現在の検索結果のサーバーをすべて選択', '选中当前搜索结果中的全部服务器', 'Select every server in the current search results'),
    ('現在の検索結果の選択を解除', '取消当前搜索结果中的选择', 'Unselect the servers in the current search results'),
    ('一致するサーバーはありません', '没有匹配的服务器', 'No matching servers'),
    ('不明な OS', '未知系统', 'Unknown OS'),
    ('サーバーノードの選択をクリアしました。', '已清空服务器节点选择。', 'Cleared server-agent selection.'),
    ('サーバーノードを更新して 1 台以上選択してください', '请先刷新并选择服务器节点', 'Refresh and select at least one server agent first'),
    ('サーバーノードを 1 台以上選択してください', '请先选择服务器节点', 'Select at least one server agent first'),
    ('開始', '启动', 'start'),
    ('停止', '停止', 'stop'),
    ('バッチ操作の一部が完了しました', '批量操作部分完成', 'Batch operation partially completed'),
    ('バッチ操作に失敗しました', '批量操作失败', 'Batch operation failed'),
    ('バッチ操作を送信しました', '批量操作已发送', 'Batch operation sent'),
    ('データ待機中', '等待数据', 'waiting for data'),
    ('待機中', '空闲', 'idle'),
    ('準備完了', '就绪', 'ready'),
    ('起動中', '启动中', 'starting'),
    ('実行中', '运行中', 'running'),
    ('停止中', '停止中', 'stopping'),
    ('完了', '完成', 'completed'),
    ('エラー', '错误', 'error'),
    ('サーバーノード {#0} が完了：合計 {#1}  成功 {#2}  失敗 {#3}  送信 {#4}', '服务器节点 {#0} 压测完成：总请求 {#1}  成功 {#2}  失败 {#3}  发送 {#4}', 'Server node {#0} finished: total {#1}  success {#2}  failed {#3}  sent {#4}'),
    ('リレーノードパッケージを生成しました。受信制御ポートは不要です。リレー：{#0}', '中继节点包已生成。服务器无需开放控制端口；中继地址：{#0}', 'Relay node bundle generated. No inbound control port is needed; relay: {#0}'),
    ('一体型パッケージを生成しました。サーバーで start-all を実行してください。ローカルの制御 URL：{#0}', '一体化包已生成。复制到服务器运行 start-all 后，本地控制地址：{#0}', 'All-in-one bundle generated. Run start-all on the server; local control URL: {#0}'),
    ('お待ちください...', '请稍候...', 'Please wait...'),
    ('公開 MQTT リレー（broker.hivemq.com）', '公共 MQTT 中继 (broker.hivemq.com)', 'public MQTT relay (broker.hivemq.com)'),
    ('招待コードを生成', '生成邀请码', 'Generate Invite'),
    ('LAN アドレスをコピー', '复制局域网地址', 'Copy LAN Address'),
    ('管理者として再起動し、ファイアウォールを開く', '以管理员重启并放行防火墙', 'Restart as admin to open firewall'),
    ('開始を一斉送信（負荷テスト設定を使用）', '广播开始（使用压测页配置）', 'Broadcast Start (uses Stress config)'),
    ('停止を一斉送信', '广播停止', 'Broadcast Stop'),
    ('ホストアドレス（LAN IP、ポートは省略可能）', '主控地址（局域网 IP，可带端口）', 'Host address (LAN IP, port optional)'),
    ('192.168.1.100:50505', '192.168.1.100:50505', '192.168.1.100:50505'),
    ('参加', '加入', 'Join'),
    ('退出', '退出', 'Leave'),
    ('共同テストの招待を生成しました', '生成协同邀请码', 'Collab invite generated'),
    ('LAN アドレス：{#0}  ← LAN 内のノード用', '局域网地址：{#0}  ← 内网节点连这个', 'LAN address: {#0}  ← for LAN nodes'),
    ('招待コード {#0} をコピーしました', '邀请码 {#0} 已复制到剪贴板', 'Invite code {#0} copied to clipboard'),
    ('開始を一斉送信：{#0}://{#1}:{#2}', '已广播开始: {#0}://{#1}:{#2}', 'Start broadcast: {#0}://{#1}:{#2}'),
    ('スマートフォンから開始を一斉送信しました：{#0}://{#1}:{#2}', '手机端已广播开始: {#0}://{#1}:{#2}', 'Start broadcast from mobile: {#0}://{#1}:{#2}'),
    ('スマートフォンから停止を一斉送信しました', '手机端已广播停止', 'Stop broadcast from mobile'),
    ('スマートフォンから共同テストのルームを閉じました', '手机端已关闭协同房间', 'Collab room closed from mobile'),
    ('共同テストの開始を一斉送信', '广播协同开始', 'Collab start broadcast'),
    ('接続中...', '正在连接...', 'Connecting...'),
    ('退出しました', '已退出', 'Left'),
    ('ホストのコマンドを受信し、開始します', '收到主控指令，开始压测', 'Received host command; starting'),
    ('負荷テストエンジンがリモート開始要求を拒否しました', '压测引擎拒绝了远程启动请求', 'The stress engine rejected the remote start request'),
    ('ホストのコマンドを受信し、停止します', '收到主控指令，停止压测', 'Received host command; stopping'),
    ('テスト完了：合計 {#0}  成功 {#1}  失敗 {#2}  送信 {#3}', '压测完成：总请求 {#0}  成功 {#1}  失败 {#2}  发送 {#3}', 'Test completed: total {#0}  success {#1}  failed {#2}  sent {#3}'),
    ('共同テストのログ {#0} 件をコピーしました', '已复制 {#0} 条协同日志', 'Copied {#0} collaborative log entries'),
    ('共同テスト', '协同测试', 'Collaborative Testing'),
    ('リレー（WAN）', '中继（外网推荐）', 'Relay (WAN)'),
    ('直接接続（LAN）', '直连（局域网）', 'Direct (LAN)'),
    ('セッションを作成', '发起协同', 'Host a Session'),
    ('最大ノード数', '最大节点数', 'Max Nodes'),
    ('セッションに参加', '加入协同', 'Join a Session'),
    ('招待コード', '邀请码', 'Invite Code'),
    ('💡 招待コードは生成後 5 分間有効です。期限内に参加してください', '💡 邀请码生成后 5 分钟内有效，请在有效期内加入', '💡 Invite code is valid for 5 minutes after generation; join within that window'),
    ('ノード名', '节点名称', 'Node Name'),
    ('共同テストのログ', '协同日志', 'Collab Log'),
    ('リレーモード：{#0}経由で接続します。外部ネットワークのノードに対応し、サーバーの設置は不要です。', '中继模式：通过 {#0} 中转，支持外网节点加入，无需部署服务器、无需公网 IP。', '中继模式：通过 {#0} 中转，支持外网节点加入，无需部署服务器、无需公网 IP。'),
    ('リレーモード：公開 MQTT ブローカー経由で接続します。外部ネットワークのノードに対応し、サーバーの設置は不要です。', 'Relay mode: routed via public MQTT broker, WAN nodes supported, no server setup needed.', 'Relay mode: routed via public MQTT broker, WAN nodes supported, no server setup needed.'),
    ('直接接続モード：ノードはホストと同じ LAN に接続してください。', '直连模式：节点需与主控在同一局域网。', 'Direct mode: nodes must be on the same LAN as the host.'),
    ('リレーモード：{#0}経由で自動接続します。招待コードだけで参加できます。', '中继模式：自动通过 {#0} 连接主控，只需输入邀请码，无需填写主控地址。', '中继模式：自动通过 {#0} 连接主控，只需输入邀请码，无需填写主控地址。'),
    ('リレーモード：公開 MQTT ブローカー経由で自動接続します。招待コードだけで参加できます。', 'Relay mode: auto-connect via public MQTT broker, only the invite code is needed.', 'Relay mode: auto-connect via public MQTT broker, only the invite code is needed.'),
    ('直接接続モード：ホストの LAN IP アドレスを入力してください。', '直连模式：请填写主控的局域网 IP 地址。', "Direct mode: enter the host's LAN IP address."),
    ('接続方式を {#0} に切り替えました。招待コードを再生成中...', '连接模式已切换为{#0}，正在按新模式自动重新生成邀请码…', 'Connection mode switched to {#0}; regenerating invite automatically...'),
    ('招待の生成に失敗しました', '生成邀请码失败', 'Invite generation failed'),
    ('共同テスト用のポートを開けません。使用中でないか確認してください。', '无法监听协同端口，请检查端口是否被占用。', 'The collaboration port could not be opened; check whether it is already in use.'),
    ('招待を生成しました：{#0}（{#1} 経由のリレー）', '已生成邀请码 {#0}（中继模式，通过 {#1} 中转）', 'Invite generated: {#0} (relay via {#1})'),
    ('招待を生成しました（LAN 直接接続）', '已生成邀请码（局域网直连模式）', 'Invite generated (LAN direct mode)'),
    ('リレーへの接続がタイムアウトしました。ネットワークを確認して再試行してください', '连接中继服务器超时，请检查网络后重试', 'Relay connection timed out; check your network and retry'),
    ('外部アドレス（UPnP 自動設定）：{#0}  ← 外部ノード用', '外网地址（UPnP 已自动映射）：{#0}  ← 外网节点连这个', 'WAN address (UPnP auto-mapped): {#0}  ← for WAN nodes'),
    ('ファイアウォール：TCP {#0} を許可済み', '防火墙：已放行 TCP {#0}', 'Firewall: TCP {#0} allowed'),
    ('ファイアウォール：TCP {#0} は未許可です。下のボタンで管理者権限を取得してください', '防火墙：尚未放行 TCP {#0}，点击下方按钮以管理员身份重启后自动放行', 'Firewall: TCP {#0} not allowed yet; click the button below to elevate'),
    ('招待コードの有効期限が切れました', '邀请码已失效', 'Invite code expired'),
    ('この招待コードでは新しいノードは参加できません。ノードを追加するには招待を再生成してください。', '该邀请码已过期，新节点无法使用它加入。如需邀请新节点，请重新生成邀请码。', 'This invite code has expired; new nodes can no longer join with it. Generate a new invite to add nodes.'),
    ('オンラインのノードなし', '暂无在线节点', 'No Online Nodes'),
    ('開始を送信する前に、少なくとも 1 台のノードの参加を待ってください。', '请等待至少一个节点加入后再广播开始指令。', 'Wait for at least one node to join before broadcasting a start command.'),
    ('入力が無効です', '参数错误', 'Invalid input'),
    ('先に負荷テスト画面で対象を設定してください', '请先在压测页填写目标', 'Set the target on the Stress page first'),
    ('共同テストは各ノードに最大 {#0} QPS を設定します。オンライン {#1} 台で、同じ対象への合計は約 {#2} QPS です。\n対象への許可と、このレートへの対応能力を再確認してください。', '协同测试将广播开始：每个节点速率上限 {#0} QPS，当前在线 {#1} 个节点（合计约 {#2} QPS 同时压向同一目标）。\n请再次确认您拥有目标授权，且目标可承受该速率。', 'Collab test will broadcast: rate cap {#0} QPS per node, {#1} node(s) online (~{#2} QPS combined against the same target).\nConfirm again that the target is authorized and can handle this rate.'),
    ('ヘッダーが無効です', '请求头格式错误', 'Invalid headers'),
    ('ヘッダーは JSON オブジェクトで指定してください。例：{"User-Agent": "FlowBench"}', '请求头必须是 JSON 对象，例如 {"User-Agent": "FlowBench"}', 'Headers must be a JSON object, for example {"User-Agent": "FlowBench"}'),
    ('招待コードを入力してください', '请填写邀请码', 'Invite code required'),
    ('ホストアドレスを入力してください', '请填写主控地址', 'Host address required'),
    ('招待コード {#0} で参加しました', '已加入，邀请码 {#0}', 'Joined with code {#0}'),
    ('共同テストに参加しました：コード={#0}', '加入协同: code={#0}', 'Joined collab: code={#0}'),
    ('負荷テストを開始中...', '正在启动压测...', 'Starting stress test...'),
    ('ワーカースレッド {#0} 個を作成中', '正在创建 {#0} 个 worker 线程', 'Creating {#0} worker threads'),
    ('ホスト設定にはオブジェクトを指定してください', '主控配置必须是对象', 'Host configuration must be an object'),
    ('このノードでは利用できないプロトコルです：{#0}', '节点不支持协议：{#0}', 'Protocol is not available on this node: {#0}'),
    ('対象アドレスがありません', '缺少目标地址', 'Target address is missing'),
    ('対象アドレスが長すぎます', '目标地址过长', 'Target address is too long'),
    ('対象アドレスが無効です', '目标地址无效', 'Target address is invalid'),
    ('ヘッダーの件数またはサイズが上限を超えています', '请求头数量或大小超出限制', 'Headers exceed the count or size limit'),
    ('開始に失敗しました', '启动失败', 'Start failed'),
    ('コピーできる共同テストのログがありません', '当前没有可复制的协同日志', 'There is no collaborative log to copy'),
    ('リレーサーバーに接続中...', '正在连接中继服务器...', 'Connecting to relay server...'),
    ('お待ちください', '请稍候', 'Please wait'),
    ('外部アドレス（IPv6、ポート転送不要）：{#0}  ← 外部ノード用', '外网地址（IPv6，无需端口映射，直连可用）：{#0}  ← 外网节点连这个', 'WAN address (IPv6, no port mapping needed): {#0}  ← for WAN nodes'),
    ('ファイアウォール設定のため、管理者として再起動を要求しています。', '请求管理员权限重启以放行防火墙。', 'Requesting admin restart to open firewall.'),
    ('管理者権限がありません', '未授权', 'Not elevated'),
    ('UAC が拒否されたため、ファイアウォールを開けませんでした', '您拒绝了 UAC 授权，防火墙未能放行', 'UAC denied; firewall not opened'),
    ('失敗', '失败', 'Failed'),
    ('中止しました', '已取消', 'Cancelled'),
    ('対象 {#0} が認可されていないため、テストをブロックしました', '目标 {#0} 未授权，测试已阻止', 'Target {#0} not authorized; test blocked'),
    ('認可の保存に失敗しました', '授权保存失败', 'Authorization Save Failed'),
    ('高レートが確認されていないため、一斉送信を中止しました', '高速率未确认，广播已取消', 'High rate not confirmed; broadcast cancelled'),
    ('ホストに接続中...', '正在连接主控...', 'Connecting to host...'),
    ('設定の形式が不正です', '配置格式错误', 'Malformed configuration'),
    ('無効なホスト設定を拒否しました：{#0}', '已拒绝无效的主控配置：{#0}', 'Rejected invalid host configuration: {#0}'),
    ('無効な共同テスト開始設定を拒否しました：{#0}', '拒绝无效协同启动配置：{#0}', 'Rejected invalid collab start configuration: {#0}'),
    ('開始コマンドが無効です', '启动指令无效', 'Invalid Start Command'),
    ('パラメーター {#0} は有効な整数ではありません', '参数 {#0} 不是有效整数', 'Parameter {#0} is not a valid integer'),
    ('パラメーター {#0} は許容範囲 {#1}～{#2} 外です', '参数 {#0} 超出允许范围 {#1}–{#2}', 'Parameter {#0} is outside the allowed range {#1}–{#2}'),
    ('停止中...', '正在停止...', 'Stopping...'),
    ('ワーカースレッドの終了を待っています', '等待 worker 线程退出', 'Waiting for worker threads to exit'),
    ('⏱ 招待の残り時間：{#0} 分 {#1} 秒（参加済みノードは接続を維持し、期限後は新規参加できません）', '⏱ 邀请码有效期：{#0}分{#1}秒（已加入节点不受影响，过期后新节点无法加入）', '⏱ Invite code expires in: {#0}m {#1}s (joined nodes stay connected; new nodes cannot join after expiry)'),
    ('⏱ 招待コードは期限切れです（参加済みノードは接続を維持し、新規参加はできません）', '⏱ 邀请码已过期（已加入节点不受影响，新节点无法加入）', '⏱ Invite code expired (joined nodes stay connected; new nodes cannot join)'),
    ('停止を一斉送信しました', '已广播停止', 'Stop broadcast'),
    ('公開 IP：{#0}（IPv4：ルーターで TCP {#1} を転送するか、リレーモードを使用してください）', '公网 IP：{#0}（IPv4，需在路由器转发 TCP {#1} 到本机，或使用中继模式）', 'Public IP: {#0} (IPv4; forward TCP {#1} on router, or use Relay mode)'),
    ('公開 IP を取得できません（リレーモードへの切り替えを検討してください）', '无法探测公网 IP（建议切换到中继模式）', 'Cannot detect public IP (consider switching to Relay mode)'),
    ('ノード {#0} が完了：合計 {#1}  成功 {#2}  失敗 {#3}  送信 {#4}', '节点 {#0} 压测完成：总请求 {#1}  成功 {#2}  失败 {#3}  发送 {#4}', 'Node {#0} finished: total {#1}  success {#2}  failed {#3}  sent {#4}'),
    ('待機中...', '等待中...', 'waiting...'),
    ('CPU 使用率 %', 'CPU %', 'CPU %'),
    ('メモリ使用率 %', '内存 %', 'Memory %'),
    ('認可済み対象のネットワーク負荷テストと性能監視', '合法授权网络压力测试与性能监控工具', 'Authorized Network Stress Testing & Performance Monitoring'),
    ('クイックスタート', '快速开始', 'Quick Start'),
    ('対象を設定 → 許可を確認 → テスト開始', '配置目标 → 确认授权 → 开始测试', 'Configure target → Confirm authorization → Start'),
    ('負荷テストを開始', '开始压力测试', 'Start Stress Test'),
    ('最近のテスト', '最近测试', 'Recent Test'),
    ('テスト履歴はまだありません', '尚无测试记录', 'No test has been run yet'),
    ('負荷テストを表示', '查看压力测试', 'View Stress Test'),
    ('CPU 使用率', 'CPU 使用率', 'CPU Usage'),
    ('メモリ使用率', '内存使用率', 'Memory Usage'),
    ('受信速度', '下行速率', 'Download'),
    ('送信速度', '上行速率', 'Upload'),
    ('システムリソースの推移', '系统资源趋势', 'System Resource Trend'),
    ('現在のテスト', '当前测试', 'Current Test'),
    ('起動中、リアルタイムデータを待っています...', '正在启动，等待实时数据...', 'Starting, waiting for live data...'),
    ('停止中、集計結果を待っています...', '正在停止，等待汇总结果...', 'Stopping, waiting for summary...'),
    ('最新の結果', '最近结果', 'Latest Result'),
    ('完了 · エラー {#0}% · 平均 {#1} ms · P99 {#2} ms', '已完成 · 错误率 {#0}% · 平均 {#1} ms · P99 {#2} ms', 'Completed · {#0}% errors · {#1} ms avg · P99 {#2} ms'),
    ('使用可能 {#0}%', '剩余 {#0}% 可用', '{#0}% available'),
    ('{#0} / {#1} GB  空き {#2} GB', '{#0} / {#1} GB  剩余 {#2} GB', '{#0} / {#1} GB  {#2} GB free'),
    ('{#0} 件の対象 · {#1}% · {#2} QPS · 成功 {#3} / 失敗 {#4}', '{#0} 个目标 · 进度 {#1}% · QPS {#2} · 成功 {#3} / 失败 {#4}', '{#0} target(s) · {#1}% · {#2} QPS · {#3} ok / {#4} failed'),
    ('{#0}% · {#1} QPS · 成功 {#2} / 失敗 {#3}', '进度 {#0}% · QPS {#1} · 成功 {#2} / 失败 {#3}', '{#0}% · {#1} QPS · {#2} ok / {#3} failed'),
    ('免責事項と利用規約', '免责声明与使用条款', 'Disclaimer & Terms of Use'),
    ('上記のすべての規約を読み、同意します', '我已知晓并同意以上全部条款', 'I have read and agree to all terms above'),
    ('同意する', '接受', 'Accept'),
    ('終了', '退出', 'Exit'),
    ('対象の許可確認', '目标授权确认', 'Target Authorization'),
    ('対象：{#0}', '目标：{#0}', 'Target: {#0}'),
    ('この対象を所有しているか、所有者から書面で許可を得ています', '我确认拥有该目标，或已获得目标所有者的书面授权', 'I own this target or have written authorization from its owner'),
    ('無許可の負荷テストが違法であることを理解し、すべての法的責任を負います', '我理解未授权压测属违法行为，并愿意承担全部法律责任', 'I understand unauthorized stress testing is illegal and I accept full liability'),
    ('許可の説明（必須。例：自分のサーバー／契約番号）', '授权说明（必填，如：自有服务器 / 合同编号等）', 'Authorization note (required, e.g. own server / contract no.)'),
    ('確認', '确认授权', 'Confirm'),
    ('ホーム', '主页', 'Home'),
    ('負荷テスト', '压力测试', 'Stress Test'),
    ('共同テスト', '协同测试', 'Collaborative'),
    ('モニター', '监控面板', 'Monitor'),
    ('監視対象', '监控对象', 'Source'),
    ('この PC', '本机', 'This PC'),
    ('この PC とサーバーノードのどちらを監視するか選びます。サーバーノードの一覧は「サーバーノード」ページの制御チャネルから取得します。', '选择监控本机还是某台服务器节点。服务器节点列表来自“服务器节点”页的控制通道。', 'Monitor this PC or a server agent. Servers come from the control channel on the Server Agents page.'),
    ('{#0}（オフライン）', '{#0}（离线）', '{#0} (offline)'),
    ('「サーバーノード」ページで Hub またはリレーに接続すると、右上の「監視対象」でサーバーに切り替えて、CPU・メモリ・ネットワークを確認できます。', '在“服务器节点”页连接 Hub 或中继后，可以在右上角“监控对象”里切换到服务器，查看它的 CPU、内存和网络。', 'Connect a Hub or relay on the Server Agents page, then pick a server under Source to see its CPU, memory and network.'),
    ('制御チャネルに接続できません：{#0}', '无法连接控制通道：{#0}', 'Cannot reach the control channel: {#0}'),
    ('このサーバーのノードは古いバージョンのため、CPU・メモリ・ネットワークのデータを送信しません。「サーバーノード」ページでノードパッケージを生成し直し、サーバー上のノードファイルを置き換えてノードを再起動してください。', '这台服务器上的节点版本较旧，不会上报 CPU、内存和网络数据。请在“服务器节点”页重新生成节点包，替换服务器上的节点文件并重启节点。', 'The agent on this server is an older version that does not report CPU, memory or network data. Generate the node again on the Server Agents page, replace the agent files on the server and restart the agent.'),
    ('このサーバーはシステムデータを読み取れません：{#0}', '这台服务器读不到系统数据：{#0}', 'This server cannot read its system data: {#0}'),
    ('サーバーノードからのデータを待っています…', '正在等待服务器节点上报数据…', 'Waiting for the server agent to report…'),
    ('サーバーノードはオフラインです。最後に受信したデータを表示しています。', '服务器节点已离线，下面是最后收到的数据。', 'The server agent is offline; showing the last data received.'),
    ('オンライン：{#0}。毎秒サンプリングし、約 2 秒ごとに更新します。', '在线：{#0}。每秒采样一次，约每 2 秒刷新。', 'Online: {#0}. Sampled every second, refreshed about every 2 seconds.'),
    ('プラグイン', '插件', 'Plugins'),
    ('設定', '设置', 'Settings'),
    ('ウィンドウを表示', '显示主窗口', 'Show Window'),
    ('終了', '退出', 'Quit'),
    ('トレイに最小化しました。終了するにはトレイのアイコンを右クリックしてください', '程序已最小化到托盘，右键托盘图标可退出', 'Minimized to tray, right-click tray icon to quit'),
    ('プラグインの画面を作成できません：{#0} — {#1}', '插件页面创建失败：{#0} — {#1}', 'Plugin page creation failed: {#0} — {#1}'),
    ('プラグインの画面を登録できません：{#0} — {#1}', '插件页面注册失败：{#0} — {#1}', 'Plugin page registration failed: {#0} — {#1}'),
    ('ツール', '工具', 'Tools'),
    ('プロトコル', '协议', 'Protocols'),
    ('画面・UI', '界面', 'UI & Pages'),
    ('その他', '其他', 'Misc'),
    ('## 新規プラグインの提出\n\n- **プラグイン ID**：{#0}\n- **名前**：{#1} / {#2}\n- **バージョン**：{#3}\n- **作者**：{#4}\n\nFlowBench クライアントから公開しました。', '## 新插件提交\n\n- **插件 ID**: {#0}\n- **名称**: {#1} / {#2}\n- **版本**: {#3}\n- **作者**: {#4}\n\n由 FlowBench 客户端一键发布。', '## New plugin submission\n\n- **Plugin ID**: {#0}\n- **Name**: {#1} / {#2}\n- **Version**: {#3}\n- **Author**: {#4}\n\nPublished from the FlowBench client.'),
    ('公開を取り下げる', '下架', 'Unpublish'),
    ('お気に入りから削除', '取消收藏', 'Remove from favorites'),
    ('お気に入りに追加', '收藏插件', 'Add to favorites'),
    ('お気に入りから削除：{#0}', '取消收藏：{#0}', 'Remove from favorites: {#0}'),
    ('お気に入りに追加：{#0}', '收藏：{#0}', 'Add to favorites: {#0}'),
    ('プラグインの公開を取り下げる', '下架插件', 'Unpublish Plugin'),
    ('プラグイン「{#0}」の公開を取り下げますか？\n\nマーケットの一覧から削除する Pull Request を作成します。PR のマージ後、他のユーザーには表示されなくなります。GitHub の認証が必要です。', '确定要下架插件「{#0}」吗？\n\n将创建一个 Pull Request 从市场索引中移除该插件，PR 合并后插件不再对用户可见。需要 GitHub 授权。', 'Unpublish plugin "{#0}"?\n\nThis will create a Pull Request removing it from the marketplace index. It will no longer be visible after the PR is merged. GitHub authorization required.'),
    ('再読み込み', '重载', 'Reload'),
    ('削除', '删除', 'Remove'),
    ('実行中', '运行中', 'Running'),
    ('無効', '已禁用', 'Disabled'),
    ('読み込み失敗', '加载失败', 'Load failed'),
    ('未読み込み', '未加载', 'Not loaded'),
    ('状態：{#0}', '状态：{#0}', 'State: {#0}'),
    ('プラグインを削除', '删除插件', 'Remove Plugin'),
    ('プラグイン「{#0}」を削除しますか？ファイルも削除されます。', '确定删除插件"{#0}"？插件文件将从磁盘移除。', 'Remove plugin "{#0}"? Its files will be deleted.'),
    ('プラグインを無効化：{#0}', '停用插件：{#0}', 'Disable plugin: {#0}'),
    ('プラグインを有効化：{#0}', '启用插件：{#0}', 'Enable plugin: {#0}'),
    ('プラグインを再読み込み：{#0}', '重载插件：{#0}', 'Reload plugin: {#0}'),
    ('プラグインを削除：{#0}', '删除插件：{#0}', 'Remove plugin: {#0}'),
    ('プラグインはアプリと同じ権限で動く第三者のコードです。信頼できる提供元のものだけをインストールしてください。免責事項も適用されます。', '插件为第三方代码，拥有与主程序相同的权限，请仅安装可信来源的插件；插件行为同样受免责声明约束。', 'Plugins are third-party code with the same privileges as the app. Only install from trusted sources; the disclaimer applies.'),
    ('プラグインをインポート…', '导入插件…', 'Import Plugin…'),
    ('プラグインフォルダを開く', '打开插件目录', 'Open Plugin Folder'),
    ('再スキャン', '重新扫描', 'Rescan'),
    ('プラグインファイルを選択', '选择插件文件', 'Select plugin file'),
    ('Python プラグイン (*.py);;すべてのファイル (*.*)', 'Python 插件 (*.py);;所有文件 (*.*)', 'Python plugin (*.py);;All files (*.*)'),
    ('スキャンが完了しました', '扫描完成', 'Rescan done'),
    ('プラグイン {#0} 個を読み込みました', '共加载 {#0} 个插件', '{#0} plugin(s) loaded'),
    ('名前・作者・説明で検索…', '搜索插件名称、作者、描述…', 'Search by name, author, description…'),
    ('プラグインを検索', '搜索插件', 'Search plugins'),
    ('検索候補を表示', '展开搜索推荐', 'Show search suggestions'),
    ('種類とインストール状態で絞り込み', '筛选类型和安装状态', 'Filter by type and install status'),
    ('お気に入りのみ', '仅看收藏', 'Favorites only'),
    ('すべてのフィルターを解除', '清除全部筛选', 'Clear all filters'),
    ('降順（クリックで切り替え）', '倒序（点击切换）', 'Descending (click to toggle)'),
    ('プラグインを公開…', '发布插件…', 'Publish a Plugin…'),
    ('更新', '刷新', 'Refresh'),
    ('人気の検索', '热门搜索', 'Popular searches'),
    ('直近 30 日のインストール数順', '按近 30 天安装次数', 'By installs in the last 30 days'),
    ('インストール統計は約 2 日遅れで反映されます。いまは新しい順に表示しています', '安装统计约有两天延迟，暂按上架时间排列', 'Install stats lag about two days; newest first for now'),
    ('インストール数は jsDelivr の公開ダウンロード統計によるもので、1 日 1 回更新されます。新しいインストールが反映されるまで約 2 日かかります。', '安装次数来自 jsDelivr 的公开下载统计，每天更新一次，新的安装大约两天后才会算进来。', "Install counts come from jsDelivr's public download statistics, which update daily; a new install shows up after about two days."),
    ('1 回インストール', '1 次安装', '1 install'),
    ('{#0} 回インストール', '{#0} 次安装', '{#0} installs'),
    ('検索履歴', '搜索历史', 'Search history'),
    ('すべてクリア', '全部清空', 'Clear all'),
    ('検索履歴をすべて削除', '清空全部搜索历史', 'Clear all search history'),
    ('候補はありません。キーワードを入力して検索してください', '暂无推荐，可直接输入关键词搜索', 'No suggestions yet; type a keyword to search'),
    ('マーケットを読み込み中…', '正在加载市场…', 'Loading marketplace…'),
    ('（オフラインキャッシュ）', '（离线缓存）', ' (offline cache)'),
    ('検索候補を非表示', '收起搜索推荐', 'Hide search suggestions'),
    ('未インストール', '未安装', 'Not installed'),
    ('インストール済み', '已安装', 'Installed'),
    ('更新あり', '可更新', 'Updates available'),
    ('すべての状態', '全部状态', 'All states'),
    ('お気に入りのみ（{#0}）', '仅看收藏 ({#0})', 'Favorites only ({#0})'),
    ('マーケットを読み込めません：{#0}\nネットワークを確認して「更新」を押してください。', '市场加载失败：{#0}\n请检查网络后点击"刷新"。', 'Failed to load marketplace: {#0}\nCheck your network and hit Refresh.'),
    ('公開を取り下げ中…', '下架中…', 'Unpublishing…'),
    ('認証が必要です', '需要授权', 'Authorization required'),
    ('ブラウザーで認証してください（コード：{#0}）。認証後、自動的に取り下げを続行します。', '请在浏览器中授权（代码 {#0}），授权后将自动继续下架。', 'Authorize in browser (code {#0}), unpublish will continue automatically.'),
    ('プラグイン {#0} 個', '共 {#0} 个插件', '{#0} plugin(s) total'),
    ('公開の取り下げに失敗しました', '下架失败', 'Unpublish failed'),
    ('ダウンロードに失敗しました', '下载失败', 'Download failed'),
    ('ブラウザーで開く', '用浏览器下载', 'Open in browser'),
    ('GitHub に接続できないか、ダウンロードが途中で切断されました。', '无法连接 GitHub，或者下载中途断开了。', 'Could not reach GitHub, or the download was interrupted.'),
    ('GitHub は現在このファイルを提供できません。', 'GitHub 暂时无法提供这个文件。', 'GitHub could not provide the file right now.'),
    ('ダウンロードしたファイルが不完全または破損していたため、削除しました。', '下载的文件不完整或已损坏，已经删除。', 'The downloaded file was incomplete or damaged, so it was deleted.'),
    ('インストーラーを保存できません。ディスクの空き容量を確認してください。', '无法保存安装包，请检查磁盘空间。', 'Could not save the installer. Check that there is enough disk space.'),
    ('ダウンロードが完了しませんでした。', '下载没有完成。', 'The download did not finish.'),
    ('「再試行」でもう一度試すか、「ブラウザーで開く」でリリースページから次のファイルをダウンロードして実行してください：\n{#0}', '点“重试”再试一次，或者点“用浏览器下载”，从发布页下载并运行：\n{#0}', 'Click Retry to try again, or Open in browser to download and run this file from the release page:\n{#0}'),
    ('ブラウザーを開けません。次のページに手動でアクセスしてください：\n{#0}', '无法打开浏览器，请手动访问：\n{#0}', 'Could not open a browser. Visit this page yourself:\n{#0}'),
    ('ブラウザーでリリースページを開きました', '已在浏览器中打开发布页', 'Opened the release page in your browser'),
    ('{#0} をダウンロードして実行すると、更新が完了します。', '下载 {#0} 后运行它，就能完成更新。', 'Download {#0} and run it to finish updating.'),
    ('リリースページを開く', '打开发布页', 'Open release page'),
    ('{#0}: {#1}', '{#0}：{#1}', '{#0}: {#1}'),
    ('マーケットに公開', '发布插件到市场', 'Publish to Marketplace'),
    ('公開方法（無料・サーバー不要）：\n1. ローカルのプラグインとアイコンを選択します。\n2. 初回の「公開」でブラウザーを開き、一度だけ認証します。\n3. 以降はワンクリックで公開できます。PR のマージ後に公開されます。', '上架流程（免费，无需服务器）：\n1. 选择要发布的本地插件和图标；\n2. 首次点击"一键发布"会打开浏览器，点一次"授权"即可；\n3. 之后每次发布只需一键，PR 合并后即上架。', 'How publishing works (free, no server):\n1. Pick the local plugin and icon;\n2. The first "Publish" click opens your browser for a one-time authorization;\n3. After that every publish is one click. It goes live once the PR is merged.'),
    ('アイコンなし', '无图标', 'No icon'),
    ('アイコンを選択（PNG/JPG）…', '选择图标 (PNG/JPG)…', 'Pick Icon (PNG/JPG)…'),
    ('ghp_xxxxxxxxxxxx (public_repo, workflow)', 'ghp_xxxxxxxxxxxx（public_repo, workflow 权限）', 'ghp_xxxxxxxxxxxx (public_repo, workflow)'),
    ('トークンを取得', '获取 Token', 'Get Token'),
    ('ワンクリックで公開', '一键发布', 'Publish (1-Click)'),
    ('JSON をコピー', '复制 JSON', 'Copy JSON'),
    ('手動で提出', '手动提交页面', 'Manual Submission'),
    ('次のコードをブラウザーに入力するか、クリックしてコピーしてください：', '请在浏览器中输入以下授权码，或直接点击复制：', 'Enter this code in your browser, or click to copy:'),
    ('クリックして認証コードをコピー', '点击复制授权码', 'Click to copy code'),
    ('ブラウザーを再度開く', '重新打开浏览器', 'Reopen Browser'),
    ('アイコンは base64 として一覧に埋め込みます（最大 64KB）。SHA-256 で整合性を確認します。トークンはローカルにのみ保存し、PR の作成に使用します。', '图标会以 base64 内嵌进索引（上限 64KB）；sha256 用于完整性校验。Token 仅保存在本地，用于创建 PR。', 'Icon is base64-embedded in the index (max 64KB); sha256 for integrity. Token is stored locally and used only to create the PR.'),
    ('閉じる', '关闭', 'Close'),
    ('アイコンを選択', '选择图标', 'Pick an icon'),
    ('画像 (*.png *.jpg *.jpeg)', '图片 (*.png *.jpg *.jpeg)', 'Images (*.png *.jpg *.jpeg)'),
    ('項目の JSON をクリップボードにコピーしました', '条目 JSON 已复制到剪贴板', 'Entry JSON copied to clipboard'),
    ('認証を要求中…', '正在请求授权…', 'Requesting authorization…'),
    ('GitHub に接続中…', '正在连接 GitHub…', 'Connecting to GitHub…'),
    ('ブラウザーでの認証待ち…', '等待浏览器授权…', 'Waiting for browser…'),
    ('開いたブラウザーで「Authorize」を押してください。開かなかった場合は右の「ブラウザーを再度開く」を押すか、github.com/login/device でコードを入力してください。', '请在打开的浏览器中点击「Authorize」完成授权。若浏览器未自动打开，请点击右侧「重新打开浏览器」，或手动访问 github.com/login/device 并输入代码。', "Click Authorize in the opened browser. If it didn't open, click 'Reopen Browser' on the right or visit github.com/login/device and enter the code."),
    ('認証コード {#0} をコピーしました', '授权码 {#0} 已复制', 'Code {#0} copied'),
    ('公開中…', '发布中…', 'Publishing…'),
    ('リポジトリを Fork 中（{#0}）…', '正在 Fork 仓库（{#0}）…', 'Forking repository ({#0})…'),
    ('プラグインファイルをアップロード中…', '正在上传插件文件…', 'Uploading plugin file…'),
    ('プラグイン一覧を更新中…', '正在更新插件索引…', 'Updating plugin index…'),
    ('提出中、手動での審査を待っています…', '正在提交，等待人工审核…', 'Submitting, awaiting manual review…'),
    ('公開に失敗しました：{#0}', '发布失败：{#0}', 'Publish failed: {#0}'),
    ('公開に失敗しました', '发布失败', 'Publish failed'),
    ('有効にする', '启用', 'Enable'),
    ('有効', '已启用', 'Enabled'),
    ('{#0} を有効にしました', '{#0} 已启用', '{#0} enabled'),
    ('ダウンロード中…', '下载中…', 'Downloading…'),
    ('再読み込みしました', '重载完成', 'Reloaded'),
    ('プラグインを再読み込みしました：{#0}', '插件已重新加载：{#0}', 'Plugin reloaded: {#0}'),
    ('不明なエラー', '未知错误', 'Unknown error'),
    ('再読み込みに失敗しました', '重载失败', 'Reload failed'),
    ('削除しました', '已删除', 'Removed'),
    ('インポートしました', '导入成功', 'Imported'),
    ('プラグインをインポートし、有効にしました', '插件已导入并启用', 'Plugin imported and enabled'),
    ('インポートに失敗しました', '导入失败', 'Import failed'),
    ('日時順', '按时间', 'Time'),
    ('名前', '按名称', 'Name'),
    ('作者', '按作者', 'Author'),
    ('バージョン', '按版本', 'Version'),
    ('状態', '按状态', 'Status'),
    ('この検索履歴を削除', '删除这条历史', 'Delete this search'),
    ('人気の検索 第 {#0} 位：{#1}', '第 {#0} 名热门搜索：{#1}', 'Popular search #{#0}: {#1}'),
    ('検索履歴：{#0}', '搜索历史：{#0}', 'Search history: {#0}'),
    ('検索履歴を削除：{#0}', '删除搜索历史：{#0}', 'Delete search history: {#0}'),
    ('適用中のフィルター：{#0}', '当前筛选：{#0}', 'Active filters: {#0}'),
    ('すべて', '全部', 'All'),
    ('昇順（クリックで切り替え）', '正序（点击切换）', 'Ascending (click to toggle)'),
    ('インストールできるプラグインはありません{#0}{#1}', '暂无可安装的插件{#0}{#1}', 'No installable plugins{#0}{#1}'),
    ('公開を取り下げる権限がありません', '无权下架', 'Unpublish not allowed'),
    ('このプラグインの公開を取り下げられるのは作者のみです。', '只有插件作者可以下架自己的插件。', 'Only the plugin publisher can unpublish this plugin.'),
    ('公開を取り下げました', '下架成功', 'Unpublished'),
    ('プラグイン {#0} の公開を取り下げました。他のユーザーには更新後に表示されなくなります。', '插件 {#0} 已从市场下架，其他用户刷新后不再显示。', 'Plugin {#0} removed from marketplace. It disappears for others after refresh.'),
    ('{#0} の取り下げ要求を提出しました。数秒後に反映されます。', '插件 {#0} 的下架请求已提交，将在几秒内自动生效。', 'Unpublish request for {#0} submitted. It will take effect within seconds.'),
    ('インストール済み', '安装成功', 'Installed'),
    ('{#0} をインストールし、有効にしました', '{#0} 已安装并启用', '{#0} installed and enabled'),
    ('インストールに失敗しました', '安装失败', 'Install failed'),
    ('ローカルのプラグイン', '本地插件', 'Local Plugins'),
    ('マーケット', '插件市场', 'Marketplace'),
    ('ローカルのプラグイン', '本地插件', 'Local plugins'),
    ('分類', '插件分类', 'Category'),
    ('GitHub トークン', 'GitHub Token', 'GitHub Token'),
    ('アイコンが大きすぎます', '图标过大', 'Icon too large'),
    ('最大 64KB、現在 {#0}KB', '上限 64KB，当前 {#0}KB', 'Max 64KB, got {#0}KB'),
    ('公開できません', '无法发布', 'Cannot publish'),
    ('先にローカルのプラグインを選択してください', '请先选择一个本地插件', 'Please select a local plugin first'),
    ('ブラウザーが開きませんでした', '浏览器未打开', "Browser didn't open"),
    ('「ブラウザーを再度開く」を押すか、コードを手動でコピーしてください', '请点击「重新打开浏览器」按钮或手动复制代码', "Click 'Reopen Browser' or copy the code manually"),
    ('プラグインファイルがありません', '插件文件缺失', 'Plugin file missing'),
    ('プラグインのソースファイルが見つかりません', '找不到插件源文件', 'Cannot find plugin source file'),
    ('リポジトリへの書き込み権限を確認しました。直接公開します…', '检测到仓库写权限，直接上架…', 'Write access detected, publishing directly…'),
    ('✓ 直接公開しました：{#0}', '✓ 已直接上架：{#0}', '✓ Published directly: {#0}'),
    ('公開しました', '发布成功', 'Published'),
    ('プラグインを公開しました。他のユーザーはマーケットを更新すると確認できます。', '插件已直接上架，其他用户刷新市场即可看到。', 'Plugin is now live. Other users will see it after refreshing the marketplace.'),
    ('✓ 提出しました。審査待ちです：{#0}', '✓ 已提交，等待审核：{#0}', '✓ Submitted, awaiting review: {#0}'),
    ('プラグインを提出しました。PR の審査とマージ後に公開されます。', '插件已提交，审核通过并合并 PR 后上架。', 'Plugin submitted. It will go live after the PR is reviewed and merged.'),
    ('日本語', '中', 'en'),
    ('プラグインはまだありません。「プラグインをインポート…」で .py ファイルを追加するか、プラグインフォルダに置いて再スキャンしてください。', '暂无插件。点击"导入插件…"添加 .py 插件文件，或将插件放入插件目录后重新扫描。', 'No plugins yet. Use "Import Plugin…" to add a .py file, or drop plugins into the folder and rescan.'),
    ('{#0} に一致するプラグインはありません。検索条件やフィルターを解除してください', '没有找到匹配 {#0} 的插件，可清空关键词或筛选', 'No plugins match {#0}; clear the query or filters'),
    ('先にプラグインを公開して認証してください。公開の取り下げにも GitHub の認証が必要です。', '请先发布一个插件完成授权，下架也需要 GitHub 身份。', 'Publish a plugin first to complete authorization; unpublish also requires GitHub identity.'),
    ('## プラグインの公開取り下げ\n\n- **プラグイン ID**：{#0}\n- **名前**：{#1}\n\nFlowBench マーケットが自動生成しました。', '## 下架插件\n\n- **插件 ID**: {#0}\n- **名称**: {#1}\n\n由 FlowBench 插件市场一键下架功能自动创建。', '## Unpublish plugin\n\n- **Plugin ID**: {#0}\n- **Name**: {#1}\n\nCreated automatically by FlowBench Marketplace.'),
    ('未読み込み', '未加载', 'not loaded'),
    ('読み取りに失敗しました', '读取失败', 'Read failed'),
    ('初回の公開はブラウザーで認証するか、GitHub トークンを入力してください', '首次发布请在浏览器中确认授权，或填写 GitHub Token', 'Confirm authorization in the browser for the first publish, or enter a GitHub Token'),
    ('更新', '更新', 'Update'),
    ('インストール', '安装', 'Install'),
    ('{#0} / {#1} 個のプラグインが一致{#2}{#3}', '匹配 {#0} / {#1} 个插件{#2}{#3}', '{#0} / {#1} plugin(s) match{#2}{#3}'),
    ('プラグイン {#0} 個{#1}{#2}', '共 {#0} 个插件{#1}{#2}', '{#0} plugin(s){#1}{#2}'),
    ('無効', '已禁用', 'disabled'),
    ('読み込み失敗', '加载失败', 'load failed'),
    ('受信 KB/s', '下行 KB/s', 'Download KB/s'),
    ('送信 KB/s', '上行 KB/s', 'Upload KB/s'),
    ('グラフを一時停止', '暂停绘图', 'Pause Charts'),
    ('履歴をクリア', '清空历史', 'Clear History'),
    ('CSV をエクスポート', '导出 CSV', 'Export CSV'),
    ('メモリ', '内存', 'Memory'),
    ('TCP 接続数', 'TCP 连接数', 'TCP Connections'),
    ('プロセス数', '进程数', 'Processes'),
    ('監視データをエクスポート', '导出监控数据', 'Export monitoring data'),
    ('CSV ファイル (*.csv)', 'CSV 文件 (*.csv)', 'CSV files (*.csv)'),
    ('表示期間', '时间窗', 'Window'),
    ('1 分', '1 分钟', '1 min'),
    ('5 分', '5 分钟', '5 min'),
    ('15 分', '15 分钟', '15 min'),
    ('CPU・メモリの推移', 'CPU / 内存趋势', 'CPU / Memory Trend'),
    ('ネットワーク通信量', '网络速率', 'Network Throughput'),
    ('データなし', '无权限', 'N/A'),
    ('グラフを再開', '继续绘图', 'Resume Charts'),
    ('データなし', '暂无数据', 'No data'),
    ('エクスポートできる監視履歴がありません', '当前没有可导出的监控历史', 'There is no monitoring history to export'),
    ('エクスポートしました', '导出成功', 'Exported'),
    ('監視データ {#0} 件をエクスポートしました', '已导出 {#0} 条监控记录', 'Exported {#0} monitoring samples'),
    ('エクスポートに失敗しました', '导出失败', 'Export failed'),
    ('設定 {#0} 項目を復元しました。変更前の設定は {#1} に保存しました。', '已恢复 {#0} 项偏好；原设置已保存为 {#1}。', 'Restored {#0} preferences; previous settings were saved as {#1}.'),
    ('カスタム…', '自定义…', 'Custom…'),
    ('テーマカラーを選択', '选择主题颜色', 'Choose Theme Color'),
    ('OK', '确定', 'OK'),
    ('色を編集', '编辑颜色', 'Edit Color'),
    ('赤', '红', 'Red'),
    ('緑', '绿', 'Green'),
    ('青', '蓝', 'Blue'),
    ('バックアップには外観・言語・テストの初期設定・トレイ・更新設定のみ含まれます。認可済みの対象、過去のテスト、トークン、プラグイン固有データ、検索履歴は含まれません。', '备份仅包含外观、语言、默认测试参数、托盘和更新偏好；不会包含授权目标、上次测试、访问令牌、插件私有数据或搜索历史。', 'Backups contain only appearance, language, test defaults, tray and update preferences; authorized targets, previous tests, access tokens, private plugin data and search history are excluded.'),
    ('設定をエクスポート…', '导出设置备份…', 'Export Settings…'),
    ('設定を復元…', '恢复设置备份…', 'Restore Settings…'),
    ('設定を初期化', '恢复偏好默认', 'Reset Preferences'),
    ('診断情報をコピー', '复制诊断摘要', 'Copy Diagnostics'),
    ('ログをエクスポート', '导出日志', 'Export Log'),
    ('ログフォルダを開く', '打开日志目录', 'Open Log Folder'),
    ('免責事項を表示', '查看免责声明', 'View Disclaimer'),
    ('更新を確認', '检查更新', 'Check for Updates'),
    ('公式サイト：{#0}', '官方网站：{#0}', 'Official Website: {#0}'),
    ('公式ドキュメント：{#0}', '官方文档：{#0}', 'Official Docs: {#0}'),
    ('GitHub：{#0}', 'GitHub 主页：{#0}', 'GitHub: {#0}'),
    ('確認中…', '检查中…', 'Checking…'),
    ('保存に失敗しました', '保存失败', 'Save Failed'),
    ('設定 {#0} を保存できません：{#1}', '无法保存设置：{#0}：{#1}', 'Could not save setting {#0}: {#1}'),
    ('保存しました', '已保存', 'Saved'),
    ('言語設定は再起動後に完全に反映されます', '界面语言将在重启后完全生效', 'Language fully applies after restart'),
    ('再起動が必要です', '需要重启', 'Restart Required'),
    ('言語設定を復元しました。再起動後に完全に反映されます。', '已恢复语言偏好，界面语言将在重启后完全生效。', 'The language preference was restored and will fully apply after restart.'),
    ('設定のバックアップをエクスポート', '导出设置备份', 'Export settings backup'),
    ('JSON 設定バックアップ (*.json)', 'JSON 设置备份 (*.json)', 'JSON settings backup (*.json)'),
    ('バックアップを保存しました', '备份已导出', 'Backup Exported'),
    ('安全な設定 {#0} 項目を保存しました。機密データは含まれていません。', '已写入 {#0} 项安全偏好，敏感数据未包含。', 'Saved {#0} safe preferences; sensitive data was excluded.'),
    ('設定のバックアップを復元', '恢复设置备份', 'Restore settings backup'),
    ('JSON 設定バックアップ (*.json);;すべてのファイル (*.*)', 'JSON 设置备份 (*.json);;所有文件 (*.*)', 'JSON settings backup (*.json);;All files (*.*)'),
    ('設定のバックアップを復元', '恢复设置备份', 'Restore Settings Backup'),
    ('バックアップ内の安全な設定で現在の設定を置き換えます。事前に settings.json.bak を作成します。認可済みの対象、トークン、プラグイン固有データ、テスト履歴は変更しません。続行しますか？', '将使用备份中的安全偏好覆盖当前偏好。恢复前会自动创建 settings.json.bak；授权目标、访问令牌、插件私有数据和测试历史不会改变。是否继续？', 'Safe preferences in the backup will replace the current preferences. A settings.json.bak file will be created first; authorized targets, access tokens, private plugin data and test history will not change. Continue?'),
    (' 許可リスト外の {#0} 項目は安全に無視しました。', ' 已安全忽略 {#0} 个非白名单字段。', ' Safely ignored {#0} non-allowlisted fields.'),
    ('設定を復元しました', '设置已恢复', 'Settings Restored'),
    ('外観・言語・テストの初期設定・トレイ・更新設定を初期化します。同意情報、認可済みの対象、トークン、プラグイン、固有データは削除しません。続行しますか？', '将重置外观、语言、默认测试参数、托盘和更新偏好。授权状态、授权目标、访问令牌、插件及其私有数据不会被清除。是否继续？', 'This resets appearance, language, test defaults, tray and update preferences. Consent, authorized targets, access tokens, plugins and private plugin data will not be cleared. Continue?'),
    ('設定を初期化しました', '偏好已重置', 'Preferences Reset'),
    ('既定の設定 {#0} 項目を復元しました。機密データは保持しています。', '已恢复 {#0} 项默认偏好，敏感状态保持不变。', 'Restored {#0} default preferences; sensitive state was preserved.'),
    ('ダーク', '深色', 'Dark'),
    ('ライト', '浅色', 'Light'),
    ('パッケージ版', '打包版本', 'Packaged'),
    ('ソース版', '源码运行', 'Source'),
    ('プライバシー：トークン、認可済み・テスト対象、プラグイン固有データ、検索履歴、ローカルの絶対パスは含まれません。', '隐私：已排除令牌、授权目标、测试目标、插件私有数据、搜索历史和本机绝对路径。', 'Privacy: tokens, authorized/test targets, private plugin data, search history and absolute local paths are excluded.'),
    ('機密情報を除いた診断情報をコピーしました。', '脱敏诊断摘要已复制到剪贴板。', 'The redacted diagnostic summary was copied to the clipboard.'),
    ('ログをエクスポート', '导出日志', 'Export log'),
    ('ログファイル (*.log *.txt)', '日志文件 (*.log *.txt)', 'Log files (*.log *.txt)'),
    ('{#0} 件', '{#0} 条记录', '{#0} entries'),
    ('テーマカラーを保存できません：{#0}', '无法保存主题颜色：{#0}', 'Could not save the theme color: {#0}'),
    ('外観', '外观', 'Appearance'),
    ('ダークモード', '深色模式', 'Dark mode'),
    ('Fluent ダークテーマ', 'Fluent 深色主题', 'Fluent dark theme'),
    ('テーマカラー', '主题颜色', 'Theme color'),
    ('ボタンやハイライトの色を変更します。すぐに反映されます', '按钮、进度环等强调色，选择后立即生效', 'Accent color for buttons and highlights; applies instantly'),
    ('画面アニメーション', '页面动画', 'Page animations'),
    ('画面切り替えとコントロールの段階的な表示を有効にします', '启用页面切换和控件依次浮现效果', 'Enable page transitions and staggered control reveals'),
    ('閉じるときにトレイへ最小化', '关闭时最小化到托盘', 'Minimize to tray on close'),
    ('ウィンドウを閉じても、トレイでアプリを実行し続けます', '关闭窗口时程序将驻留系统托盘', 'Keep app running in system tray when closing window'),
    ('システム起動時に自動起動', '开机自启动', 'Launch at startup'),
    ('システムへのサインイン時に FlowBench を自動起動します（トレイ常駐が有効な場合はトレイに静かに起動します）', '登录系统时自动启动 FlowBench（开启托盘驻留时将静默启动到托盘）', 'Automatically launch FlowBench on system sign-in (starts silently in tray when minimize-to-tray is enabled)'),
    ('システム起動時の自動起動を有効にしました', '已开启开机自启动', 'Launch at startup enabled'),
    ('システム起動時の自動起動を無効にしました', '已关闭开机自启动', 'Launch at startup disabled'),
    ('自動起動設定を更新できません：{#0}', '无法更新开机自启动设置：{#0}', 'Could not update startup setting: {#0}'),
    ('起動時に更新を自動確認', '启动时自动检查更新', 'Auto-check for updates on launch'),
    ('新しいバージョンが利用できるときに通知します', '发现新版本时弹窗提示', 'Show notification when new version is available'),
    ('中国本土ミラー', '中国大陆镜像', 'Mainland China mirror'),
    ('更新確認やプラグインのダウンロードに Gitee ミラー（https://gitee.com/flowbench-org/flowbench）を優先使用します', '优先使用 Gitee 镜像（https://gitee.com/flowbench-org/flowbench）检查更新与下载插件', 'Prefer the Gitee mirror (https://gitee.com/flowbench-org/flowbench) for update checks and marketplace plugins'),
    ('中国本土ミラー（Gitee）を有効にしました', '已开启中国大陆镜像（Gitee）', 'Mainland China mirror (Gitee) enabled'),
    ('中国本土ミラーを無効にし、GitHub に戻しました', '已关闭中国大陆镜像，已切回 GitHub', 'Mainland China mirror disabled; switched back to GitHub'),
    ('Gitee ミラー：{#0}', 'Gitee 镜像：{#0}', 'Gitee Mirror: {#0}'),
    ('Gitee ミラーにはまだリリースが公開されていません。リリースページを開くか、中国本土ミラーを無効にしてください。', 'Gitee 镜像暂未发布发行版，请前往发布页查看或关闭中国大陆镜像。', 'No release has been published on the Gitee mirror yet. Open the release page or disable the Mainland China mirror.'),
    ('中国本土ミラーではインストール統計を利用できないため、公開日順に表示します', '中国大陆镜像暂不支持安装统计，按上架时间排列', 'Install stats are unavailable on the Mainland China mirror; newest first'),
    ('Gitee ミラーではファイルごとのダウンロード統計が提供されないため、人気検索は公開日順に表示されます。', 'Gitee 镜像不提供单文件下载统计，热门搜索将按插件上架时间排列。', 'The Gitee mirror does not provide per-file download statistics; popular searches are sorted by release date.'),
    ('Gitee ミラーが一時的にリクエストを制限しています。しばらくしてから再試行するか、リリースページを開いてください。', 'Gitee 镜像暂时限制了查询次数，请过一会儿再试，或者打开发布页查看。', 'Gitee mirror is limiting requests for now. Try again later, or open the release page.'),
    ('Gitee ミラーに接続できません。ネットワーク設定を確認してください。', '连不上 Gitee 镜像，请检查网络设置。', 'Could not reach the Gitee mirror. Check your network settings.'),
    ('Gitee ミラーから予期しない応答が返されました。しばらくしてから再試行してください。', 'Gitee 镜像返回了意外的结果，请稍后再试。', 'Gitee mirror sent an unexpected reply. Try again later.'),
    ('現在のバージョン v{#0} は Gitee ミラーの最新バージョンと一致しています。', '当前版本 v{#0}，与 Gitee 镜像最新版本一致。', 'You are on the latest version (v{#0}) on the Gitee mirror.'),
    ('「更新へ」をクリックすると、ブラウザーで Gitee リリースページが開きます。', '点“去更新”将在浏览器中打开 Gitee 发布页下载安装包。', 'Click Update to open the Gitee Releases page in your browser.'),
    ('Gitee ミラーに接続中…', '正在连接 Gitee 镜像…', 'Connecting to Gitee mirror…'),
    ('Gitee ミラーに接続できないか、ダウンロードが途中で切断されました。', '无法连接 Gitee 镜像，或者下载中途断开了。', 'Could not reach the Gitee mirror, or the download was interrupted.'),
    ('Gitee ミラーは現在このファイルを提供できません。', 'Gitee 镜像暂时无法提供这个文件。', 'Gitee mirror could not provide the file right now.'),
    ('自動（システム）', '跟随系统', 'Auto (system)'),
    ('簡体字中国語', '简体中文', 'Simplified Chinese'),
    ('言語', '界面语言', 'Language'),
    ('システムの言語に合わせる（既定）', '跟随系统语言自动选择（默认）', 'Auto-follow system language (default)'),
    ('初期設定', '默认参数', 'Defaults'),
    ('既定の同時実行数', '默认并发线程', 'Default concurrency'),
    ('初期スレッド数', '新会话的初始线程数', 'Initial thread count'),
    ('タイムアウト（ms）', '超时(ms)', 'Timeout (ms)'),
    ('リクエストごとの制限時間', '单请求超时时间', 'Per-request timeout'),
    ('既定のレート上限', '默认速率上限(QPS)', 'Default rate cap'),
    ('トークンバケットの補充レート', '令牌桶填充速率', 'Token bucket fill rate'),
    ('既定のテスト時間（秒）', '默认持续时间(秒)', 'Default duration (s)'),
    ('新しいテストの初期実行時間', '新会话的初始测试时长', 'Initial test duration for new sessions'),
    ('既定のパケットサイズ（バイト）', '默认报文大小(字节)', 'Default packet size (bytes)'),
    ('TCP・UDP・プラグインプロトコルのペイロードサイズ', 'TCP、UDP 与插件协议的发送载荷大小', 'Payload size for TCP, UDP and plugin protocols'),
    ('負荷テストエンジン', '压测引擎', 'Load engine'),
    ('自動（推奨）', '自动（推荐）', 'Auto (recommended)'),
    ('ネイティブエンジン（Rust）', '原生引擎（Rust）', 'Native engine (Rust)'),
    ('Python エンジン', 'Python 引擎', 'Python engine'),
    ('エンジン', '引擎选择', 'Engine'),
    ('自動：ネイティブエンジンが見つかればそれを使い、なければ Python エンジンを使います。対象は HTTP/HTTPS のみで、TCP・UDP・ICMP とプラグインプロトコルは常に Python エンジンを使います。', '自动：找到原生引擎就用它，否则用 Python 引擎。只影响 HTTP/HTTPS；TCP、UDP、ICMP 和插件协议始终使用 Python 引擎。', 'Auto uses the native engine when it is found, else the Python engine. Only HTTP/HTTPS; TCP, UDP, ICMP and plugin protocols always use the Python engine.'),
    ('ネイティブエンジンが見つかりました：', '已找到原生引擎：', 'Native engine found: '),
    ('ネイティブエンジンが見つかりません。「ネイティブエンジン（Rust）」を選んでいる間は HTTP/HTTPS のテストを開始できません。「自動（推奨）」を選んでください。', '未找到原生引擎：选择“原生引擎（Rust）”时 HTTP/HTTPS 压测无法启动，请改用“自动（推荐）”。', 'Native engine not found: while “Native engine (Rust)” is selected, HTTP/HTTPS tests cannot start. Choose “Auto (recommended)” instead.'),
    ('ネイティブエンジンが見つかりません。HTTP/HTTPS のテストには Python エンジンを使います。', '未找到原生引擎，HTTP/HTTPS 压测将使用 Python 引擎。', 'Native engine not found; HTTP/HTTPS tests use the Python engine.'),
    ('バックアップと診断', '备份与诊断', 'Backup & Diagnostics'),
    ('監査ログ', '审计日志', 'Audit Log'),
    ('このアプリについて', '关于', 'About'),
    ('適法に許可されたテストにのみ使用してください。', '仅用于合法授权的性能测试。', 'For legally authorized testing only.'),
    ('公式サイト', '官网', 'Website'),
    ('ドキュメント', '文档', 'Documentation'),
    ('作者', '作者', 'Author'),
    ('テーマ設定を保存できません：{#0}', '无法保存主题设置：{#0}', 'Could not save the theme setting: {#0}'),
    ('アニメーション設定を保存できません：{#0}', '无法保存动画设置：{#0}', 'Could not save the animation setting: {#0}'),
    ('言語設定を保存できません：{#0}', '无法保存语言设置：{#0}', 'Could not save the language setting: {#0}'),
    ('不明', '未知', 'Unknown'),
    ('はい', '是', 'Yes'),
    ('いいえ', '否', 'No'),
    ('機密情報を除いた診断概要', '脱敏诊断摘要', 'Redacted Diagnostic Summary'),
    ('生成日時：', '生成时间：', 'Generated: '),
    ('アプリのバージョン：', '应用版本：', 'App version: '),
    ('OS：', '操作系统：', 'OS: '),
    ('Python：', 'Python：', 'Python: '),
    ('PySide6 / Qt：', 'PySide6 / Qt：', 'PySide6 / Qt: '),
    ('Fluent Widgets：', 'Fluent Widgets：', 'Fluent Widgets: '),
    ('テーマ／アクセントカラー：', '主题 / 强调色：', 'Theme / accent: '),
    ('タスクバーとトレイのアイコンをテーマに合わせる', '任务栏与托盘图标跟随主题', 'Adaptive taskbar & tray icons'),
    ('有効にすると、ダークモード時にタスクバーとシステムトレイのアイコンもダーク版に切り替わります。無効にすると常にライト版アイコンを使用します', '开启后，深色模式下任务栏和系统托盘图标也会切换为深色样式；关闭则始终保持浅色图标', 'Switch taskbar and system tray icons to the dark variant in dark mode; keep the light icon when off'),
    ('アイコンのテーマ連動：', '图标跟随深浅色：', 'Adaptive icons: '),
    ('言語：', '语言：', 'Language: '),
    ('画面アニメーション：', '页面动画：', 'Page animations: '),
    ('既定のスレッド数／タイムアウト／QPS：', '默认线程 / 超时 / QPS：', 'Defaults threads / timeout / QPS: '),
    ('既定の時間／パケット：', '默认时长 / 数据包：', 'Default duration / packet: '),
    ('トレイ最小化／自動更新：', '最小化到托盘 / 自动更新：', 'Tray minimize / auto update: '),
    ('負荷テストエンジン：', '压测引擎：', 'Load engine: '),
    ('中国本土ミラー：', '中国大陆镜像：', 'Mainland China mirror: '),
    ('開けませんでした', '打开失败', 'Open Failed'),
    ('同時実行スレッド', '并发线程', 'Threads'),
    ('レート上限', '速率上限', 'Rate limit'),
    ('パケットサイズ', '报文大小', 'Packet size'),
    ('タイムアウト', '超时', 'Timeout'),
    ('設定フォルダの書き込み可否：', '设置目录可写：', 'Settings directory writable: '),
    ('監査ログ：', '审计日志：', 'Audit log: '),
    ('クラッシュログ：', '崩溃日志：', 'Crash log: '),
    ('プラグイン（総数／実行中／無効／エラー／未読み込み）：', '插件（总数/运行/禁用/错误/未加载）：', 'Plugins (total/running/disabled/error/unloaded): '),
    ('エクスポートに失敗しました', '导出失败', 'Export Failed'),
    ('設定のバックアップを書き込めません：{#0}', '无法写入设置备份：{#0}', 'Could not write the settings backup: {#0}'),
    ('復元に失敗しました', '恢复失败', 'Restore Failed'),
    ('バックアップが無効、非対応、または書き込めません：{#0}', '备份无效、版本不兼容或无法写入：{#0}', 'The backup is invalid, incompatible, or could not be written: {#0}'),
    ('初期化に失敗しました', '重置失败', 'Reset Failed'),
    ('既定の設定を保存できません：{#0}', '无法保存默认偏好：{#0}', 'Could not save default preferences: {#0}'),
    ('システム', '跟随系统', 'System'),
    ('利用可能（{#0} バイト）', '可用（{#0} 字节）', 'Available ({#0} bytes)'),
    ('見つかりません', '不存在', 'Not found'),
    ('コピーに失敗しました', '复制失败', 'Copy Failed'),
    ('診断情報を作成できません：{#0}', '无法生成诊断摘要：{#0}', 'Could not create the diagnostic summary: {#0}'),
    ('ネットワーク負荷テストと性能監視', '网络压力测试与性能监控', 'Network Stress Testing & Performance Monitoring'),
    ('タイムアウト', '超时', 'Timeout'),
    ('接続拒否', '连接被拒', 'Connection refused'),
    ('接続リセット', '连接被重置', 'Connection reset'),
    ('ネットワークに到達できません', '网络不可达', 'Unreachable'),
    ('DNS 名前解決失敗', 'DNS 解析失败', 'DNS resolution failed'),
    ('TLS ハンドシェイク失敗', 'TLS 握手失败', 'TLS handshake failed'),
    ('証明書エラー', '证书错误', 'Certificate error'),
    ('接続が閉じられました', '连接已关闭', 'Connection closed'),
    ('接続エラー', '连接错误', 'Connection error'),
    ('ICMP 応答なし', 'ICMP 无响应', 'ICMP no reply'),
    ('OS エラー {#0}', '系统错误 {#0}', 'OS error {#0}'),
    ('概要をコピー', '复制摘要', 'Copy Summary'),
    ('レポートをエクスポート', '导出报告', 'Export Report'),
    ('テストはまだ実行していません。', '尚未执行测试。', 'No test executed yet.'),
    ('設定をエクスポート', '导出配置', 'Export Config'),
    ('JSON 設定 (*.json)', 'JSON 配置 (*.json)', 'JSON Config (*.json)'),
    ('設定をインポート', '导入配置', 'Import Config'),
    ('JSON 設定 (*.json);;すべてのファイル (*.*)', 'JSON 配置 (*.json);;所有文件 (*.*)', 'JSON Config (*.json);;All Files (*.*)'),
    ('https://example.com\n127.0.0.1\napi.example.com', 'https://example.com\n127.0.0.1\napi.example.com', 'https://example.com\n127.0.0.1\napi.example.com'),
    ('プラグインの対象', '插件目标', 'Plugin Targets'),
    ('準備完了', '就绪', 'Ready'),
    ('最新のエラー：—', '最近失败原因：—', 'Last error: —'),
    ('開始', '开始测试', 'Start'),
    ('停止', '停止测试', 'Stop'),
    ('注意：すべての対象で許可の確認が必要です。レートはトークンバケットで制限されます。', '提示：所有目标须先通过授权确认；速率与并发受令牌桶限速保护。', 'Note: every target requires authorization; rate is capped by token bucket.'),
    ('設定のプレビューです。実測値は上に表示されます。', '配置预览 · 不会自动开始测试，实际性能以运行统计为准。', 'Configuration preview only; measured performance appears above.'),
    ('合計 {#0} 秒', '共 {#0} 秒', '{#0} seconds in total'),
    ('対象ごとに {#0} スレッド × {#1} 対象', '每目标 {#0} 个线程 × {#1} 个目标', '{#0} threads per target × {#1} targets'),
    ('対象ごとに上限 {#0} QPS × {#1} 対象。実測レートではありません。', '每目标上限 {#0} QPS × {#1} 个目标；并非实测速率。', '{#0} QPS cap per target × {#1} targets; not a measured rate.'),
    ('無効な対象アドレスが {#0} 件あります。先に修正してください。', '有 {#0} 个地址无法解析，请先修正。', '{#0} invalid target address(es); correct them first.'),
    ('認可をすべて削除', '清空授权记录', 'Clear Authorizations'),
    ('保存済みの対象の認可をすべて削除します。次回のテスト前に再確認が必要になります。続行しますか？', '将删除本机保存的全部目标授权。下次测试这些目标时需要重新确认，是否继续？', 'All saved target authorizations will be removed. You will need to confirm them again before the next test. Continue?'),
    ('対象の認可をすべて削除しました', '已清空全部目标授权记录', 'All target authorizations cleared'),
    ('クリアしました', '已清空', 'Cleared'),
    ('対象の認可を削除しました', '目标授权记录已删除', 'Target authorizations removed'),
    ('負荷テストを開始（{#0} 対象）：{#1} スレッド={#2} レート={#3} 時間={#4} 秒', '开始压测({#0}目标): {#1} threads={#2} rate={#3} duration={#4}s', 'Starting stress test ({#0} target(s)): {#1} threads={#2} rate={#3} duration={#4}s'),
    ('テスト実行中...', '测试进行中...', 'Test in progress...'),
    ('起動中...', '启动中...', 'Starting...'),
    ('負荷テストを手動で停止しました', '手动停止压测', 'Stress test stopped manually'),
    ('完了', '已完成', 'Completed'),
    ('対象 {#0} 件  |  実行時間 {#1}\n', '共 {#0} 个目标  |  持续 {#1}\n', '{#0} targets  |  Duration {#1}\n'),
    ('合計 {#0}  成功 {#1}  失敗 {#2}（エラー率 {#3}%）\n', '合计 {#0}  成功 {#1}  失败 {#2}（错误率 {#3}%）\n', 'Total {#0}  success {#1}  failed {#2} (error rate {#3}%)\n'),
    ('平均遅延 {#0} ms   P50 {#1} ms   P90 {#2} ms   P99 {#3} ms\n', '平均延迟 {#0} ms   P50 {#1} ms   P90 {#2} ms   P99 {#3} ms\n', 'Avg latency {#0} ms   P50 {#1} ms   P90 {#2} ms   P99 {#3} ms\n'),
    ('総送信量 {#0}   レート上限 {#1} QPS', '总发送流量 {#0}   速率上限 {#1} QPS', 'Total sent {#0}   Rate cap {#1} QPS'),
    (', ', '，', ', '),
    ('x', '×', 'x'),
    ('負荷テスト完了：合計={#0} 成功={#1} 失敗={#2} エラー={#3}', '压测完成: total={#0} success={#1} fail={#2} errors={#3}', 'Stress test finished: total={#0} success={#1} fail={#2} errors={#3}'),
    ('対象をインポートしました', '已导入目标', 'Targets imported'),
    ('プラグインから {#0} 件を取得しました', '来自插件：共 {#0} 个', 'From plugin: {#0} item(s)'),
    ('レポートの概要をコピーしました', '报告摘要已复制到剪贴板', 'Report summary copied to clipboard'),
    ('形式を選択', '选择导出格式', 'Choose format'),
    ('レポートをエクスポート', '导出报告', 'Export report'),
    ('すべてのファイル (*.*)', '所有文件 (*.*)', 'All files (*.*)'),
    ('集計レポート', '汇总报告', 'Summary Report'),
    ('エクスポートできません', '无法导出', 'Cannot Export'),
    ('エクスポートする前に少なくとも 1 件の対象を入力してください', '请至少填写一个目标地址', 'Enter at least one target before exporting'),
    ('{#0} に保存しました', '已保存到 {#0}', 'Saved to {#0}'),
    ('設定をエクスポートしました：{#0}', '配置已导出: {#0}', 'Config exported: {#0}'),
    ('インポートできません', '无法导入', 'Cannot Import'),
    ('テストを実行中です。先に停止してください', '测试正在运行中，请先停止', 'Test is running; stop it first'),
    ('インポートに失敗しました', '导入失败', 'Import Failed'),
    ('設定ファイルの形式が無効です', '配置文件格式无效', 'Config file has invalid format'),
    ('バージョンについて', '版本提示', 'Version Notice'),
    ('新しい FlowBench（v{#0}）の設定ファイルです。一部の設定は無視される場合があります。', '配置文件来自更新版本的 FlowBench（v{#0}），部分设置可能无法识别。', 'Config is from a newer FlowBench (v{#0}); some settings may be ignored.'),
    ('対象 {#0} 件を読み込みました', '已加载 {#0} 个目标配置', 'Loaded {#0} target(s)'),
    ('設定をインポートしました：{#0}', '配置已导入: {#0}', 'Config imported: {#0}'),
    ('対象の設定', '目标配置', 'Target Configuration'),
    ('対象アドレス（1 行につき 1 件、複数対象の同時テストに対応）', '目标地址（每行一个，支持多目标同时测试）', 'Targets (one per line; multiple targets run in parallel)'),
    ('同時実行スレッド数（対象ごと）', '并发线程数（每目标）', 'Concurrency Threads (per target)'),
    ('実行時間', '持续时间', 'Duration'),
    ('秒', '秒', 'sec'),
    ('分', '分钟', 'min'),
    ('時間', '小时', 'hour'),
    ('日', '天', 'day'),
    ('ヘッダー（HTTP、任意）', '请求头(HTTP, 可选)', 'Headers (HTTP, optional)'),
    ('認可済みの対象', '已授权目标', 'Authorized Targets'),
    ('状態', '运行状态', 'Status'),
    ('成功', '成功', 'Success'),
    ('平均遅延（ms）', '平均延迟(ms)', 'Avg Latency (ms)'),
    ('稼働スレッド数', '活跃线程', 'Active Threads'),
    ('テスト計画', '测试计划', 'Test plan'),
    ('対象数', '目标数量', 'Target count'),
    ('合計同時実行数', '总并发上限', 'Total concurrency'),
    ('合計レート上限', '总速率上限', 'Total rate limit'),
    ('対象を追加すると、許可の確認状況を表示します。', '添加目标后显示授权进度。', 'Add targets to see authorization progress.'),
    ('（なし）', '（暂无）', '(none)'),
    ('削除に失敗しました', '清空失败', 'Clear Failed'),
    ('認可の変更を保存できません：{#0}', '授权记录无法保存：{#0}', 'Could not save authorization changes: {#0}'),
    ('少なくとも 1 件の対象を入力してください', '请至少输入一个目标地址', 'Enter at least one target'),
    ('対象ごとのレート上限は {#0} QPS、合計 {#1} 対象（合計約 {#2} QPS）です。すべての対象への許可と、このレートへの対応能力を再確認してください。', '每个目标速率上限 {#0} QPS，共 {#1} 个目标（合计约 {#2} QPS）。请再次确认您拥有全部目标授权，且目标可承受该速率。', 'Rate cap is {#0} QPS per target, {#1} target(s) total (~{#2} QPS combined). Confirm again that all targets are authorized and can handle this rate.'),
    ('負荷テストを開始できません。設定を確認してください', '无法启动压测，请检查配置', 'Cannot start stress test, check configuration'),
    ('起動前に負荷テストを中止しました', '压测在启动前已取消', 'Stress test cancelled before startup'),
    ('実行中 · 対象 {#0} 件', '运行中 · {#0} 个目标', 'Running · {#0} targets'),
    ('最新のエラー：{#0}', '最近失败原因：{#0}', 'Last error: {#0}'),
    ('秒', '秒', 's'),
    ('• {#0}://{#1}  合計 {#2} 成功 {#3} 失敗 {#4}（{#5}%）平均 {#6} ms  {#7}\n', '• {#0}://{#1}  共 {#2} 成功 {#3} 失败 {#4}（{#5}%）平均 {#6} ms  {#7}\n', '• {#0}://{#1}  total {#2} ok {#3} fail {#4} ({#5}%) avg {#6} ms  {#7}\n'),
    ('対象 {#0}://{#1}  |  実行時間 {#2}\n', '目标 {#0}://{#1}  |  持续 {#2}\n', 'Target {#0}://{#1}  |  Duration {#2}\n'),
    ('合計 {#0}  成功 {#1}  失敗 {#2}（エラー率 {#3}%）\n', '总请求 {#0}  成功 {#1}  失败 {#2}（错误率 {#3}%）\n', 'Total {#0}  Success {#1}  Failed {#2} (error rate {#3}%)\n'),
    ('失敗の原因：{#0}', '失败原因分布：{#0}', 'Failure reasons: {#0}'),
    ('対象なし', '无目标', 'No targets'),
    ('プラグインから対象が返されませんでした', '该插件未返回任何目标', 'The plugin returned no targets'),
    ('レポートなし', '暂无报告', 'No report'),
    ('先に負荷テストを実行してください', '请先执行一次压测', 'Run a stress test first'),
    ('現在のレポートにコピーできる内容がありません', '当前报告没有可复制的内容', 'The current report has no content to copy'),
    ('レポートをエクスポートしました：{#0}', '报告已导出: {#0}', 'Report exported: {#0}'),
    ('レポートをエクスポートしました（CSV）：{#0}', '报告已导出(CSV): {#0}', 'Report exported (CSV): {#0}'),
    ('{#0} → {#1}', '{#0} → {#1}', '{#0} → {#1}'),
    ('レポートをエクスポートしました（{#0}）：{#1}', '报告已导出({#0}): {#1}', 'Report exported ({#0}): {#1}'),
    ('設定が無効です', '配置无效', 'Invalid Config'),
    ('設定ファイルに対象がありません', '配置文件缺少目标地址', 'Config file is missing targets'),
    ('設定ファイルの形式が不正です：{#0}', '配置文件格式错误：{#0}', 'Bad config format: {#0}'),
    ('ファイルに書き込めません：{#0}', '无法写入文件：{#0}', 'Cannot write file: {#0}'),
    ('ファイルを読み込めません：{#0}', '无法读取文件：{#0}', 'Cannot read file: {#0}'),
    ('設定ファイルのバージョン指定が無効です', '配置文件版本字段无效', 'Config file has an invalid version field'),
    ('ポート', '端口', 'Port'),
    ('プロトコル', '协议', 'Protocol'),
    ('レート上限（QPS）', '速率上限(QPS)', 'Rate Limit (QPS)'),
    ('認可済み {#0} / {#1} · 確認が必要です', '已授权 {#0} / {#1} · 尚有目标需要确认', 'Authorized {#0} / {#1} · Confirmation required'),
    ('認可済み {#0} / {#1} · すべての対象を認可済み', '已授权 {#0} / {#1} · 所有目标已授权', 'Authorized {#0} / {#1} · All targets authorized'),
    ('無効な対象：{#0}', '无效目标：{#0}', 'Invalid target: {#0}'),
    ('高レートが確認されていないため、中止しました', '高速率未确认，测试已取消', 'High rate not confirmed; cancelled'),
    ('プラグインから対象を取得できません', '插件目标获取失败', 'Plugin target fetch failed'),
    ('上限を報告していません（旧バージョンのノード）', '未报告上限（旧版节点）', 'Limits not reported (older agent)'),
    ('ノードの上限', '节点上限', 'Agent limits'),
    ('スレッド', '线程', 'threads'),
    ('ノードはこの上限を超えるタスクを拒否します。あとからサーバーの agent.json で max_rate、max_duration、max_threads を変更でき、変更後はノードを再起動してください。', '节点会拒绝超过这些上限的任务。以后也可以改服务器上 agent.json 里的 max_rate、max_duration、max_threads，改完重启节点。', 'The agent refuses jobs above these limits. You can change max_rate, max_duration and max_threads in agent.json on the server later, then restart the agent.'),
    ('レートがノードの上限を超えています', '速率超过节点上限', "the rate is over the agent's limit"),
    ('時間がノードの上限を超えています', '时长超过节点上限', "the duration is over the agent's limit"),
    ('スレッド数がノードの上限を超えています', '线程数超过节点上限', "the thread count is over the agent's limit"),
    ('パケットサイズがノードの上限を超えています', '数据包大小超过节点上限', "the packet size is over the agent's limit"),
    ('ノードはこのプロトコルに対応していません', '节点不支持这个协议', 'the agent does not support this protocol'),
    ('対象がノードの許可リストにありません', '目标不在节点的授权列表里', "the target is not on the agent's allow-list"),
    ('ノードではすでにタスクが実行中です', '节点上已经有任务在运行', 'a job is already running on the agent'),
    ('コマンドの時刻がノードの時計と {#0} 秒ずれているため拒否されました。サーバーとこのパソコンの時刻を確認してください', '命令时间和节点的时钟相差 {#0} 秒，节点拒绝了它；请检查服务器和本机的系统时间', "the command's time is {#0} s off the agent's clock, so it was refused; check the time on the server and on this computer"),
    ('サーバーの時計はこのパソコンより約 {#0} 分進んでいます。5 分を超えてずれると、ノードは送られたコマンドを拒否します。', '服务器时钟比本机快约 {#0} 分钟；相差超过 5 分钟时，节点会拒绝发来的命令。', "The server's clock is about {#0} min ahead of this computer's; beyond 5 minutes the agent refuses commands."),
    ('サーバーの時計はこのパソコンより約 {#0} 分遅れています。5 分を超えてずれると、ノードは送られたコマンドを拒否します。', '服务器时钟比本机慢约 {#0} 分钟；相差超过 5 分钟时，节点会拒绝发来的命令。', "The server's clock is about {#0} min behind this computer's; beyond 5 minutes the agent refuses commands."),
    ('レートは 0 より大きくする必要があります', '速率必须大于 0', 'the rate must be more than 0'),
    ('時間は 0 より大きくする必要があります', '时长必须大于 0', 'the duration must be more than 0'),
    ('スレッド数は 0 より大きくする必要があります', '线程数必须大于 0', 'the thread count must be more than 0'),
    ('パケットサイズは 0 より大きくする必要があります', '数据包大小必须大于 0', 'the packet size must be more than 0'),
    ('上限内で実行', '按上限运行', 'Run within limits'),
    ('、', '、', ', '),
    ('選択したノードはどれもこのタスクを実行できません：', '所选节点都不能运行这个任务：', 'None of the selected agents can run this job: '),
    ('、', '；', '; '),
    ('このタスクは一部のノードの上限を超えているため、そのまま送るとノードに拒否されます：', '这次任务超过了部分节点的上限，直接发送会被节点拒绝：', 'This job is over the limits of some agents, which would refuse it:'),
    ('各ノードの上限内で実行できます。キャンセルして負荷テストの設定を下げるか、サーバーの agent.json で上限を上げてからノードを再起動することもできます。', '可以按各节点的上限运行；也可以取消，调低压力测试页的设置，或在服务器的 agent.json 里调高上限后重启节点。', "Run it within each agent's limits, or cancel and lower the Stress page settings, or raise the limits in agent.json on the server and restart the agent."),
    ('ノードの上限を超えています', '超出节点上限', "Over the agents' limits"),
    ('キャンセルしました：タスクがノードの上限を超えています。', '已取消：任务超出节点上限。', "Cancelled: the job is over the agents' limits."),
    ('上限 {#0} QPS · {#1} 秒 · {#2} スレッド', '上限 {#0} QPS · {#1} 秒 · {#2} 线程', 'Limits {#0} QPS · {#1} s · {#2} threads'),
    ('{#0} プロトコルに対応していません', '不支持 {#0} 协议', 'does not support {#0}'),
    ('レート {#0} QPS（上限 {#1}）', '速率 {#0} QPS（上限 {#1}）', 'rate {#0} QPS (limit {#1})'),
    ('時間 {#0} 秒（上限 {#1}）', '时长 {#0} 秒（上限 {#1}）', 'duration {#0} s (limit {#1})'),
    ('スレッド {#0}（上限 {#1}）', '线程 {#0}（上限 {#1}）', 'threads {#0} (limit {#1})'),
    ('パケット {#0} バイト（上限 {#1}）', '数据包 {#0} 字节（上限 {#1}）', 'packet size {#0} bytes (limit {#1})'),
    ('• {#0}：{#1}（スキップします）', '• {#0}：{#1}，将跳过', '• {#0}: {#1}; it will be skipped'),
    ('…ほか {#0} 台。すべてログに記録しました', '……还有 {#0} 台，完整列表见日志', '…and {#0} more; the log lists them all'),
    ('ノード {#0} は上限内で実行します：{#1} QPS、{#2} 秒、{#3} スレッド', '节点 {#0} 按上限运行：{#1} QPS、{#2} 秒、{#3} 线程', 'Agent {#0} runs within its limits: {#1} QPS, {#2} s, {#3} threads'),
    ('サーバーノード {#0} がタスクを拒否しました：{#1}', '服务器节点 {#0} 拒绝了任务：{#1}', 'Server node {#0} refused the job: {#1}'),
    ('ノードの上限：毎秒最大 {#0} リクエスト、1 タスク最長 {#1} 秒、最大 {#2} スレッド。変更するには、サーバーの agent.json で max_rate、max_duration、max_threads を編集してからノードを再起動してください。', '节点上限：每秒最多 {#0} 次请求，单个任务最长 {#1} 秒，最多 {#2} 个线程。要调整，就改服务器上 agent.json 里的 max_rate、max_duration、max_threads，然后重启节点。', 'Agent limits: at most {#0} requests per second, {#1} s per job and {#2} threads. To change them, edit max_rate, max_duration and max_threads in agent.json on the server, then restart the agent.'),
    ('削除済み', '已删除', 'deleted'),
    ('選択項目を削除', '删除所选', 'Delete selected'),
    ('選択したサーバーをこのパソコンの一覧から削除します。更新や再起動後も削除状態を保ちます。', '从本机列表删除所选服务器，刷新或重启后保持删除。', "Remove selected servers from this computer's list, including after refresh or restart."),
    ('削除済みを復元…', '恢复已删除…', 'Restore deleted…'),
    ('現在の制御チャネルの一覧に戻すサーバーを選択します。', '选择要恢复到当前控制通道列表的服务器。', "Choose servers to restore to the current control channel's list."),
    ('ノードを更新してください', '请刷新节点', 'Refresh to load agents'),
    ('これらのサーバーをこのパソコンの一覧から削除しますか？更新や再起動後も自動では表示されません。「削除済みを復元」から戻せます。\nサーバー上の Agent と実行中のタスクは動作を続けます。タスクを停止する場合はキャンセルし、先に「サーバーのタスクを停止」を押してください。', '确定从本机列表删除这些服务器？刷新和重启后不会自动出现，可通过“恢复已删除”重新添加。\n服务器上的 Agent 和正在运行的任务会继续运行；需要停止任务时请先取消并点击“停止服务器任务”。', "Remove these servers from this computer's list? They stay removed after refresh or restart. Use Restore deleted to add them again.\nThe Agent and any running jobs will continue on the server. To stop a job, cancel and use Stop server job first."),
    ('サーバーを削除', '删除服务器', 'Delete servers'),
    ('削除', '删除', 'Delete'),
    ('このパソコンの一覧から {#0} 台のサーバーを削除しました。', '已从本机列表删除 {#0} 个服务器。', "Deleted {#0} server(s) from this computer's list."),
    ('サーバーを削除しました', '服务器已删除', 'Servers deleted'),
    ('「削除済みを復元」から戻せます。', '可通过“恢复已删除”重新添加。', 'Use Restore deleted to add them again.'),
    ('{#0} 台のサーバーを復元しました。ノードを更新しています。', '已恢复 {#0} 个服务器，正在刷新节点。', 'Restored {#0} server(s); refreshing agents.'),
    ('削除済みサーバーを復元', '恢复已删除服务器', 'Restore deleted servers'),
    ('選択項目を復元', '恢复所选', 'Restore selected'),
    ('復元するサーバーを選択', '选择要恢复的服务器', 'Choose servers to restore'),
    ('復元後、現在の制御チャネルを更新します。動作中で接続可能なノードは一覧に再表示されます。', '恢复后会刷新当前控制通道；节点仍在运行且连接可用时，将重新出现在列表中。', 'After restoring, the current control channel is refreshed. Running, reachable agents reappear in the list.'),
    ('ほか {#0} 台のサーバー', '另有 {#0} 个服务器', 'and {#0} more servers'),
    ('削除するサーバーを先に選択してください', '请先选择要删除的服务器', 'Select servers to delete first'),
    ('削除記録を保存できません：{#0}', '无法保存删除记录：{#0}', 'Could not save deleted servers: {#0}'),
    ('復元記録を保存できません：{#0}', '无法保存恢复记录：{#0}', 'Could not save restored servers: {#0}'),
    ('MCP サーバー（AI Agent）', 'MCP 服务器（AI Agent）', 'MCP Server (AI Agent)'),
    ('内蔵 HTTP MCP サーバーを有効にする', '启用内置 HTTP MCP 服务器', 'Enable built-in HTTP MCP server'),
    ('AI エージェント（Claude、Codex、Antigravity など）がローカルの Streamable HTTP 経由で FlowBench のすべての機能を呼び出せるようにします。', '允许 AI Agent（Claude、Codex、Antigravity 等）通过本地 Streamable HTTP 接口调用 FlowBench 的全部功能。', 'Allow AI agents (Claude, Codex, Antigravity, etc.) to call all FlowBench features over local Streamable HTTP.'),
    ('待ち受けポート', '监听端口', 'Listen port'),
    ('ローカルループバック 127.0.0.1 のみで待ち受けます。実行中に変更すると自動的に再起動します。', '仅监听本机回环 127.0.0.1；修改后若服务运行中将自动重启。', 'Listens on loopback 127.0.0.1 only; restarts automatically if currently running.'),
    ('任意の Bearer アクセストークン', '可选 Bearer 访问令牌', 'Optional Bearer token'),
    ('ランダム生成', '随机生成', 'Generate'),
    ('アクセストークン（任意）', '访问令牌（可选）', 'Access token (optional)'),
    ('設定すると、HTTP MCP クライアントは Authorization: Bearer <トークン> ヘッダーを送信する必要があります。', '配置后，HTTP MCP 客户端需在请求头携带 Authorization: Bearer <令牌>。', 'When set, HTTP MCP clients must send Authorization: Bearer <token>.'),
    ('stdio 設定をコピー', '复制 stdio 配置', 'Copy stdio config'),
    ('HTTP 設定をコピー', '复制 HTTP 配置', 'Copy HTTP config'),
    ('実行中：', '运行中：', 'Running: '),
    ('起動に失敗しました：', '启动失败：', 'Failed to start: '),
    ('有効（起動待ち）：', '已启用（待启动）：', 'Enabled (pending start): '),
    ('停止中。コマンドラインから python mcp_server.py を実行して stdio モードで AI エージェントを接続することもできます。', '未运行。也可以直接通过命令行运行 python mcp_server.py 以 stdio 模式接入 AI Agent。', 'Stopped. You can also connect AI agents over stdio using: python mcp_server.py'),
    ('MCP サーバーを起動しました', 'MCP 服务器已启动', 'MCP Server Started'),
    ('MCP の起動に失敗しました', 'MCP 启动失败', 'MCP Start Failed'),
    ('MCP サーバーを停止しました', 'MCP 服务器已停止', 'MCP Server Stopped'),
    ('内蔵 HTTP MCP サーバーを停止しました。', '内置 HTTP MCP 服务已关闭。', 'Built-in HTTP MCP server stopped.'),
    ('MCP の再起動に失敗しました', 'MCP 重启失败', 'MCP Restart Failed'),
    ('アクセストークンを生成しました', '已生成访问令牌', 'Token Generated'),
    ('新しい MCP Bearer アクセストークンを保存しました。', '已保存新的 MCP Bearer 访问令牌。', 'Saved new MCP Bearer access token.'),
    ('MCP 設定をコピーしました', '已复制 MCP 配置', 'MCP Config Copied'),
    ('{#0} クライアント設定 JSON をクリップボードにコピーしました。', '已将 {#0} 客户端配置 JSON 复制到剪贴板。', 'Copied {#0} client configuration JSON to the clipboard.'),
    ('テーマを切り替えています...', '正在切换主题...', 'Switching theme...'),
    ('ダークモードを適用しています', '正在应用深色模式', 'Applying dark mode'),
    ('ライトモードを適用しています', '正在应用浅色模式', 'Applying light mode'),
    ('テーマカラーを適用しています...', '正在应用主题颜色...', 'Applying theme color...'),
    ('画面の配色を更新しています', '正在更新界面配色', 'Updating interface accent color'),
    ('Android コンパニオンアプリのダウンロード', '安卓伴侣应用下载', 'Android Companion App Download'),
    ('GitHub リポジトリ：{#0}', 'GitHub 仓库：{#0}', 'GitHub Repository: {#0}'),
    ('一時停止', '暂停', 'Pause'),
    ('無効なプラグイン ID です', '无效的插件 ID', 'Invalid plugin ID'),
    ('SHA-256 チェックサムがないか、無効です', '缺少或无效的 SHA-256 校验和', 'Missing or invalid SHA-256 checksum'),
    ('このノードのエンジンは一時停止と再開に対応していません（ノードまたはネイティブエンジンを更新してください）', '节点当前引擎不支持暂停/恢复（请升级节点或原生引擎）', 'the agent engine does not support pause/resume (update the agent or native engine)'),
    ('有効にすると、インストールパッケージに自動起動設定が含まれます。起動スクリプトの初回実行時に、Linux では systemd サービスまたは crontab の @reboot、Windows では起動時のタスクまたはスタートアップ項目が自動登録されます。登録解除用のスクリプトも付属します。', '开启后，安装包会包含开机自启配置：首次运行启动脚本会自动注册开机自启（Linux 自动安装 systemd 服务或 crontab @reboot，Windows 自动注册开机计划任务/启动项），并附带卸载自启脚本。', 'When enabled, the bundle includes boot auto-start: running the start script registers auto-start automatically (systemd service or crontab @reboot on Linux; Task Scheduler or Startup entry on Windows) and includes an uninstall script.'),
    ('続行', '继续', 'Resume'),
    ('自動起動（有効）：\n- Windows：{#0} または install-autostart.cmd を実行すると、自動起動が登録されます（管理者の場合はシステム起動時のタスク {#1}、一般ユーザーの場合はログオン時のタスクまたはスタートアップ項目）。解除するには uninstall-autostart.cmd を実行してください。\n- Linux：./{#2} または ./install-autostart.sh を実行すると、systemd サービス {#3} が自動登録され、起動します（systemd がない場合は crontab の @reboot に登録）。解除するには ./uninstall-autostart.sh を実行してください。', '开机自启（已启用）：\n- Windows：运行 {#0}（或直接运行 install-autostart.cmd）会自动注册开机自启（管理员运行时创建系统启动任务 {#1}，普通用户创建登录自启任务/启动项）；需要取消时运行 uninstall-autostart.cmd。\n- Linux：运行 ./{#2}（或直接运行 ./install-autostart.sh）会自动注册并启动 systemd 服务 {#3}（无 systemd 时写入 crontab @reboot）；需要取消时运行 ./uninstall-autostart.sh。', 'Start on boot (enabled):\n- Windows: running {#0} (or install-autostart.cmd) registers auto-start automatically (an ONSTART scheduled task {#1} when run as administrator, or a logon task / Startup entry otherwise); run uninstall-autostart.cmd to remove it.\n- Linux: running ./{#2} (or ./install-autostart.sh) installs and starts the systemd service {#3} (or falls back to a crontab @reboot entry); run ./uninstall-autostart.sh to remove it.'),
    ('[エラー] {#0}', '[错误] {#0}', '[error] {#0}'),
    ('サーバーの自動起動', '服务器开机自启', 'Start server on boot'),
    ('FlowBench 統合サーバーノード\n\n管理アドレス：{#0}\n\nWindows：展開後に windows フォルダーを開き、start-all.cmd を右クリックして管理者として実行し、ファイアウォールでポート {#1} を許可してください。\nLinux スクリプトは Hub のヘルスチェックに合格してから Agent を起動します。\nLinux：展開後に linux フォルダーで chmod +x start-all.sh && ./start-all.sh を実行し、TCP {#2} を許可してください。\n起動後、ローカル GUI のサーバーノード画面でノードを更新してください。\nローカルに生成される .ca.pem 証明書は GUI が管理側に接続するために必要です。削除しないでください。\nこのパッケージはランダムに生成した自己署名証明書を使用し、ご自身のサーバーの管理専用です。\nテスト対象は、ご自身が所有するか、書面で許可を得たものに限ります。', 'FlowBench 一体化服务器节点\n\n控制地址：{#0}\n\nWindows：解压后进入 windows，右键以管理员运行 start-all.cmd，并允许防火墙端口 {#1}。\nLinux 脚本会等待 Hub 健康检查通过后再启动 Agent。\nLinux：解压后进入 linux，执行 chmod +x start-all.sh && ./start-all.sh，并放行 TCP {#2}。\n启动完成后，在本地 GUI 服务器节点页点击刷新节点。\n本地会同时生成 .ca.pem 证书文件；不要删除它，GUI 需要它连接控制端。\n这个包使用随机自签名证书，仅用于你自己的服务器控制面。\n只对你拥有或取得书面授权的目标执行测试。', 'FlowBench all-in-one server node\n\nControl URL: {#0}\n\nWindows: extract, open windows, run start-all.cmd as administrator, and allow TCP {#1}.\nLinux: extract, open linux, run chmod +x start-all.sh && ./start-all.sh, and open TCP {#2}. The script waits for the Hub health check before starting the Agent.\nAfter it starts, click Refresh agents in the local GUI.\nA .ca.pem certificate is generated beside the ZIP; keep it because the GUI needs it to connect.\nThis package uses a random self-signed certificate for your own control plane only.\nUse only targets you own or are authorized to test.'),
    ('サーバーを {#0} 台選択中…', '已选 {#0} 个服务器…', '{#0} server(s) selected…'),
    ('一時停止中', '已暂停', 'paused'),
    ('不明', '未知', 'unknown'),
    ('一時停止', '暂停', 'pause'),
    ('再開', '恢复', 'resume'),
    ('[ポーリング] {#0}', '[轮询] {#0}', '[poll] {#0}'),
    ('自動起動が有効です。サーバーで起動スクリプトを実行すると自動登録されます（解除用スクリプト付き）。', '已开启开机自启：在服务器运行启动脚本即可自动注册开机自启（含卸载脚本）。', 'Start-on-boot enabled: running the start script on the server registers auto-start automatically (uninstall script included).'),
    ('リレーモード：{#0} 経由で外部ネットワークのノードも参加できます。サーバーの構築やグローバル IP アドレスは不要です。', '中继模式：通过 {#0} 中转，支持外网节点加入，无需部署服务器、无需公网 IP。', 'Relay mode: routed via {#0}, WAN nodes supported, no server setup needed.'),
    ('リレーモード：{#0} 経由でコントローラーに自動接続します。招待コードだけで接続でき、コントローラーのアドレスは不要です。', '中继模式：自动通过 {#0} 连接主控，只需输入邀请码，无需填写主控地址。', 'Relay mode: auto-connect via {#0}, only the invite code is needed.'),
    ('現在のテスト（一時停止中）', '当前测试（已暂停）', 'Current Test (Paused)'),
    ('{#0}{#1} 件の対象 · {#2}% · {#3} QPS · 成功 {#4} / 失敗 {#5}', '{#0}{#1} 个目标 · 进度 {#2}% · QPS {#3} · 成功 {#4} / 失败 {#5}', '{#0}{#1} target(s) · {#2}% · {#3} QPS · {#4} ok / {#5} failed'),
    ('{#0}{#1}% · {#2} QPS · 成功 {#3} / 失敗 {#4}', '{#0}进度 {#1}% · QPS {#2} · 成功 {#3} / 失败 {#4}', '{#0}{#1}% · {#2} QPS · {#3} ok / {#4} failed'),
    ('スマートフォン連携', '手机互联', 'Mobile Companion'),
    ('現在の GitHub アカウントはこのプラグインの公開者ではありません', '当前 GitHub 账号不是该插件的发布者', 'GitHub account is not the plugin publisher'),
    ('PR の作成に失敗しました（{#0}）：{#1}', '创建 PR 失败（{#0}）：{#1}', 'PR creation failed ({#0}): {#1}'),
    ('plugins-index.json が見つかりません', '未找到 plugins-index.json', 'plugins-index.json not found'),
    ('インデックスにプラグイン {#0} が見つかりません', '在索引中未找到插件 {#0}', 'Plugin {#0} not found in index'),
    ('ネットワーク', '网络', 'Network'),
    ('現在オンライン', '当前在线', 'Online now'),
    ('アクティビティの記録はまだありません', '尚无活动记录', 'No activity yet'),
    ('{#0} 秒前', '{#0} 秒前', '{#0}s ago'),
    ('{#0} 分前', '{#0} 分钟前', '{#0}m ago'),
    ('Android 版 FlowBench と接続すると、この PC とサーバーノードの状態をスマートフォンでリアルタイムに確認し、タスクの開始、一時停止、停止を遠隔操作できます。両端末を同じ LAN に接続するか、Tailscale などで相互接続してください（本ソフトウェアは NAT 越えのサービスを提供しません）。', '连接 FlowBench 安卓客户端，在手机上实时查看本机及服务器节点状态，并远程控制任务的启动、暂停与停止。两台设备需位于同一局域网，或通过 Tailscale 等组网工具互联（本软件不提供内网穿透服务）。', 'Pair with the FlowBench Android app to monitor this PC and server agents and remotely start, pause, or stop tasks. Both devices must share the same LAN or a virtual LAN such as Tailscale (no built-in tunneling is provided).'),
    ('Windows ファイアウォールで許可', '放行 Windows 防火墙', 'Allow in Windows Firewall'),
    ('ペアリングコードを更新', '刷新配对码', 'New Pairing Code'),
    ('ヒント：読み取り後に接続できない場合は、両端末が同じ Wi-Fi、LAN または Tailscale ネットワークに接続されていることを確認し、上の「Windows ファイアウォールで許可」をクリックしてください。', '提示：如果手机扫描后无法连接，请确认两台设备已接入同一 Wi-Fi / 局域网或同一 Tailscale 网络，并点击上方“放行 Windows 防火墙”。', 'Tip: if Android cannot reach this PC after scanning, verify both devices share the same Wi-Fi/LAN or Tailscale network and allow the port in Windows Firewall.'),
    ('サービスを開始して QR コードを生成', '开启服务并生成二维码', 'Enable Service & Show QR'),
    ('ペアリングコードをコピー', '复制配对码', 'Copy Code'),
    ('アドレスをコピー', '复制地址', 'Copy Address'),
    ('1. Android 端末で FlowBench を開き、設定ウィザードに進みます\n2. 上の QR コードを読み取るか、アドレスとペアリングコードを手動で入力します\n3. ペアリング後は使用率、進捗、サーバーノードをリアルタイムで確認し、タスクを遠隔操作できます', '1. 在安卓手机上打开 FlowBench 客户端并进入设置向导\n2. 扫描上方二维码，或手动输入地址与配对码\n3. 配对成功后即可实时查看占用、进度、服务器节点并远程控制任务', '1. Open FlowBench on your Android device and start the setup wizard\n2. Scan the QR code above, or enter the address and pairing code manually\n3. Once paired, monitor usage, progress, and server nodes, and control tasks remotely'),
    ('ペアリング済みの Android 端末', '已配对的安卓设备', 'Paired Android Devices'),
    ('すべて削除', '全部移除', 'Revoke All'),
    ('ペアリング済みの端末はありません。上のサービスを開始し、Android 版 FlowBench で QR コードを読み取ってください。', '尚未配对任何手机设备。开启上方服务并用 FlowBench 安卓版扫描二维码即可连接。', 'No Android devices paired yet. Enable the service above and scan the QR code from FlowBench Android.'),
    ('ペアリング用 QR コードを更新中...', '正在刷新配对二维码...', 'Refreshing Pairing QR...'),
    ('新しいペアリングコードを生成し、QR コードを再描画しています', '正在生成新的配对码并重新绘制二维码', 'Generating a new pairing code and QR image'),
    ('ペアリングコードをコピーしました', '已复制配对码', 'Pairing Code Copied'),
    ('接続先アドレスをコピーしました', '已复制连接地址', 'Address Copied'),
    ('ペアリングコードの残り有効時間 {#0}:{#1}（ペアリング後に自動更新）', '配对码有效期剩余 {#0}:{#1}（配对后自动刷新）', 'Pairing code expires in {#0}:{#1} (rotates after pairing)'),
    ('ペアリング済みの Android 端末（{#0}）', '已配对的安卓设备（{#0}）', 'Paired Android Devices ({#0})'),
    ('ペアリング済み端末を削除', '移除已配对设备', 'Remove Paired Device'),
    ('端末「{#0}」を削除しますか？この端末のアクセス権は直ちに失われ、再度 QR コードを読み取ってペアリングする必要があります。', '确定移除设备“{#0}”？移除后该手机将立即失去访问权限，需要重新扫码配对。', 'Remove device “{#0}”? It will immediately lose access and must scan the QR code again to reconnect.'),
    ('すべてのスマートフォンを削除', '移除全部手机设备', 'Revoke All Mobile Devices'),
    ('ペアリング済みの Android 端末をすべて削除しますか？すべての端末で再度 QR コードを読み取ってペアリングする必要があります。', '确定移除所有已配对的安卓设备？所有手机都需要重新扫码配对。', 'Remove all paired Android devices? Every phone will need to scan the QR code again.'),
    ('VPN / 仮想 LAN', 'VPN / 虚拟局域网', 'VPN / Virtual LAN'),
    ('LAN', '局域网', 'LAN'),
    ('仮想ネットワークアダプター', '虚拟网卡', 'Virtual'),
    ('カスタム', '自定义', 'Custom'),
    ('接続サービスの設定', '连接服务设置', 'Companion Service'),
    ('スマートフォン連携サービスを有効にする', '启用手机互联服务', 'Enable Mobile Companion'),
    ('LAN のポートで Android 版 FlowBench からのペアリングと操作の要求を待ち受けます。', '在局域网端口监听来自 FlowBench 安卓版的配对与控制请求。', 'Listen on a LAN port for pairing and control requests from FlowBench Android.'),
    ('スマートフォンと PC の通信に使用する TCP ポート（既定値 18765）。変更時にサービスが稼働中の場合は自動的に再起動します。', '手机与电脑通信使用的 TCP 端口（默认 18765）；修改后若服务运行中会自动重启。', 'TCP port used between Android and this PC (default 18765); restarts automatically if running.'),
    ('優先ネットワークアドレス', '优先网络地址', 'Preferred address'),
    ('QR コードには利用可能な LAN と Tailscale の全アドレスが自動的に含まれます。スマートフォンはここで選択したアドレスから接続を試みます。', '二维码会自动包含所有可用局域网与 Tailscale 地址，手机将优先尝试此处选中的地址。', 'The QR code includes all active LAN and Tailscale addresses; Android tries the selected one first.'),
    ('スマートフォンからのタスク操作を許可', '允许手机远程控制任务', 'Allow remote task control'),
    ('有効にすると、スマートフォンから PC とサーバーのタスクを開始、一時停止、再開、停止できます。無効の場合は監視のみ可能です。', '开启后手机可启动、暂停、恢复和停止电脑及服务器任务；关闭后手机仅能只读监控。', 'When enabled, paired phones can start, pause, resume, and stop PC and server jobs; when off, phones are read-only.'),
    ('スマートフォンからの PC のシャットダウンを許可', '允许手机远程关闭电脑', 'Allow remote PC shutdown'),
    ('有効にすると、ペアリング済みのスマートフォンから再確認後にこの PC をシャットダウンできます（遠隔操作の許可も必要です）。', '开启后已配对手机可在二次确认后远程关闭此电脑（需同时开启远程控制）。', 'When enabled, paired phones can shut down this PC after confirmation (requires remote control).'),
    ('QR コードでスマートフォンを接続', '扫码连接手机', 'Scan to Pair'),
    ('スマートフォンのペアリングが完了しました', '手机配对成功', 'Android Paired'),
    ('接続済み端末：{#0}', '已连接设备：{#0}', 'Connected device: {#0}'),
    ('自動選択（推奨）', '自动选择（推荐）', 'Auto (recommended)'),
    ('スマートフォン連携を開始中...', '正在开启手机互联...', 'Starting Mobile Companion...'),
    ('LAN ポートにバインドし、ペアリング用 QR コードを生成しています', '正在绑定局域网端口并生成配对二维码', 'Binding LAN port and generating pairing QR code'),
    ('スマートフォン連携を停止中...', '正在停止手机互联...', 'Stopping Mobile Companion...'),
    ('LAN の待ち受けポートを閉じています', '正在关闭局域网监听端口', 'Closing LAN listening port'),
    ('待ち受けポートを変更中...', '正在切换监听端口...', 'Switching Listen Port...'),
    ('ポート {#0} に再バインドし、QR コードを更新しています', '正在重新绑定端口 {#0} 并更新二维码', 'Rebinding port {#0} and refreshing QR code'),
    ('TCP ポート {#0} の許可を要求しました（管理者の承認画面が表示されたら「はい」をクリックしてください）。', '已请求放行 TCP 端口 {#0}（如弹出管理员授权窗口请点击“是”）。', 'Requested firewall rule for TCP port {#0} (confirm the UAC prompt if shown).'),
    ('Windows ファイアウォールに許可規則を追加しました（TCP {#0}）。', '已添加 Windows 防火墙放行规则（TCP {#0}）。', 'Added Windows Firewall inbound rule for TCP port {#0}.'),
    ('ファイアウォールで許可', '防火墙放行', 'Firewall Rule'),
    ('ファイアウォールで自動的に許可できませんでした', '未能自动放行防火墙', 'Firewall Rule Failed'),
    ('Windows ファイアウォールで TCP ポート {#0} の受信を手動で許可してください（{#1}）。', '请手动在 Windows 防火墙中允许入站 TCP 端口 {#0}（{#1}）。', 'Please manually allow inbound TCP port {#0} in Windows Firewall ({#1}).'),
    ('サービスは稼働していません', '服务未运行', 'Service Stopped'),
    ('先にスマートフォン連携サービスを有効にしてください。', '请先启用手机互联服务。', 'Enable the Mobile Companion service first.'),
    ('スマートフォン連携サービスを有効にすると\nここにペアリング用 QR コードが表示されます', '开启手机互联服务后\n将在此显示配对二维码', 'Enable Mobile Companion\nto display the pairing QR code'),
    ('サービスは開始されていません', '服务未启动', 'Service is stopped'),
    ('LAN の IP アドレスが見つかりません。ネットワーク接続を確認してください（ポート {#0}）', '未检测到局域网 IP，请检查网络连接（端口 {#0}）', 'No LAN IP detected; check network adapters (port {#0})'),
    ('サービスの開始に失敗しました', '服务启动失败', 'Failed to Start'),
    ('スマートフォン連携サービスを開始しました', '手机互联服务已启动', 'Mobile Companion Started'),
    ('ポート {#0} で待ち受けています。Android 端末で QR コードを読み取ってペアリングできます。', '正在监听端口 {#0}，可用安卓端扫码配对。', 'Listening on port {#0}; ready to pair from Android.'),
    ('停止中です。開始すると LAN / Tailscale アドレスでスマートフォンからの QR コードによるペアリングを待ち受けます。', '未运行。开启后会在局域网 / Tailscale 地址上等待手机扫码配对。', 'Stopped. Enable to accept LAN / Tailscale pairing from FlowBench Android.'),
    ('利用可能なアドレス：', '可用地址：', 'Addresses: '),
    ('削除', '移除', 'Remove'),
    ('オンライン', '在线', 'Online'),
    ('ペアリング済み', '已配对', 'Paired'),
    ('ポートの変更に失敗しました', '端口切换失败', 'Port Change Failed'),
    ('操作に失敗しました', '操作失败', 'Operation Failed'),
    ('スマートフォン連携サービスを停止しました', '手机互联服务已停止', 'Mobile Companion Stopped'),
    ('スマートフォンからの接続要求の受け付けを停止しました。', '已停止接收手机连接请求。', 'Stopped accepting mobile companion connections.'),
    ('ペアリングコードを更新しました', '配对码已刷新', 'Pairing Code Refreshed'),
    ('以前の QR コードは無効です。新しい QR コードを読み取ってください。', '旧的二维码已失效，请扫描新二维码。', 'Previous QR code invalidated; scan the new QR code.'),
    ('対象ごとに {#0} スレッド × {#1} 件の対象', '每目标 {#0} 个线程 × {#1} 个目标', '{#0} threads per target × {#1} target(s)'),
    ('対象ごとの上限 {#0} QPS × {#1} 件の対象。実測値ではありません。', '每目标上限 {#0} QPS × {#1} 个目标；并非实测速率。', '{#0} QPS cap per target × {#1} target(s); not a measured rate.'),
    ('負荷テストを再開', '恢复压测任务', 'Stress test resumed'),
    ('負荷テストを一時停止', '暂停压测任务', 'Stress test paused'),
    ('一時停止中', '已暂停', 'Paused'),
    ('一時停止中 · 対象 {#0} 件', '已暂停 · {#0} 个目标', 'Paused · {#0} targets'),
]
_EXTRA = {
    "Japanese Language Pack": "日本語言語パック",
    "日语语言包": "日本語言語パック",
    "English": "英語",
    "On": "オン", "Off": "オフ",
    "开启": "オン", "关闭": "閉じる",
    "开": "オン", "关": "オフ",
    "Open": "開く", "Save": "保存", "Save As": "名前を付けて保存",
    "&Open": "開く(&O)", "&Save": "保存(&S)", "&Cancel": "キャンセル(&C)",
    "&Yes": "はい(&Y)", "&No": "いいえ(&N)",
    "Cut": "切り取り", "Copy": "コピー", "Paste": "貼り付け",
    "Undo": "元に戻す", "Redo": "やり直し", "Select All": "すべて選択",
    "Delete": "削除", "Cancel": "キャンセル", "Close": "閉じる",
    "Minimize": "最小化", "Maximize": "最大化", "Restore": "元に戻す",
    "Show navigation menu": "ナビゲーションを表示",
    "Navigation": "ナビゲーション", "Back": "戻る", "More": "その他",
    "Original": "元の色", "New": "新しい色",
    "Apply": "適用", "Help": "ヘルプ", "Browse": "参照",
}
_DISCLAIMER = (
    "このツールは、ご自身が所有している対象、または書面でテストの許可を得た対象の性能テスト専用です。\n\n"
    "1. 無許可で他者のシステムに負荷テストを行うことは、多くの法域で違法です。\n"
    "2. レートと同時実行数が対象システムの処理能力を超えないようにしてください。\n"
    "3. すべてのテスト操作は監査ログに記録されます。\n"
    "4. このツールの使用に伴う結果については、使用者がすべての責任を負います。\n\n"
    "続行すると、上記の規約を読み、理解し、同意したものとみなされます。"
)
_SLOT = re.compile(r"\{#(\d+)\}")
_EXACT = {}
_PAIRS = {}
_TEMPLATES = []
_UNITS = {"sec": "秒", "秒": "秒", "min": "分", "分钟": "分",
          "hour": "時間", "小时": "時間", "day": "日", "天": "日"}
_NUMERIC_UNIT = re.compile(r"^([0-9][0-9,.]*\s+)(sec|min|hour|day|秒|分钟|小时|天)$")


def _pattern(source):
    parts = []
    offset = 0
    seen = set()
    for match in _SLOT.finditer(source):
        parts.append(re.escape(source[offset:match.start()]))
        key = "value" + match.group(1)
        parts.append(f"(?P={key})" if key in seen else f"(?P<{key}>[^\n]*?)")
        seen.add(key)
        offset = match.end()
    parts.append(re.escape(source[offset:]))
    return re.compile("".join(parts))


def _render(template, values):
    return _SLOT.sub(lambda match: values["value" + match.group(1)], template)


for _japanese, _chinese, _english in _RESOURCES:
    if not _SLOT.search(_chinese) and not _SLOT.search(_english):
        _PAIRS[(_chinese, _english)] = _japanese
    for _source in (_chinese, _english):
        if _SLOT.search(_source):
            if _source != _japanese and re.search(r"\w", _SLOT.sub("", _source)):
                _TEMPLATES.append((_pattern(_source), _japanese, len(_SLOT.sub("", _source))))
        else:
            _EXACT.setdefault(_source, _japanese)
_EXACT.update(_EXTRA)
_TEMPLATES.sort(key=lambda entry: entry[2], reverse=True)
_patched = False
_original = {}
_changed = weakref.WeakKeyDictionary()
_watcher = None
_qt_translator = None


def translate(value):
    if not isinstance(value, str) or not value:
        return value
    if value in _EXACT:
        return _EXACT[value]
    for pattern, japanese, _length in _TEMPLATES:
        match = pattern.fullmatch(value)
        if match:
            return _render(japanese, match.groupdict())
    unit = _NUMERIC_UNIT.fullmatch(value)
    if unit:
        return unit.group(1) + _UNITS[unit.group(2)]
    if "\n" in value:
        return "".join(translate(line.rstrip("\r\n")) + line[len(line.rstrip("\r\n")):]
                       for line in value.splitlines(keepends=True))
    return value


def _swap_refs(old, new):
    for module_name, module in list(sys.modules.items()):
        if module is None or not (module_name == "main" or module_name.startswith(("app.", "flowbench_plugin_"))):
            continue
        for name, value in list(vars(module).items()):
            if value is old:
                setattr(module, name, new)


def _set_text(widget, getter_name, setter_name, *arguments, converter=translate):
    getter = getattr(widget, getter_name, None)
    setter = getattr(widget, setter_name, None)
    if not callable(getter) or not callable(setter):
        return
    try:
        source = getter(*arguments)
        translated = converter(source)
        if source != translated:
            key = (getter_name, setter_name, arguments)
            previous = _changed.setdefault(widget, {}).get(key)
            original = previous[0] if previous and previous[1] == source else source
            setter(*arguments, translated)
            _changed[widget][key] = (original, translated)
    except (AttributeError, RuntimeError, TypeError):
        pass


def _convert_widget(widget):
    from PySide6.QtCore import QSignalBlocker
    from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QTextEdit

    blocker = QSignalBlocker(widget)
    if isinstance(widget, (QLineEdit, QPlainTextEdit, QTextEdit)):
        _set_text(widget, "placeholderText", "setPlaceholderText")
    else:
        if not widget.property("searchTerm"):
            _set_text(widget, "text", "setText")
        for getter, setter in (("getOnText", "setOnText"), ("getOffText", "setOffText")):
            _set_text(widget, getter, setter, converter=lambda value: {
                "On": "オン", "Off": "オフ", "开启": "オン", "关闭": "オフ"
            }.get(value, translate(value)))
        _set_text(widget, "title", "setTitle")
        for getter, setter in (("itemText", "setItemText"), ("tabText", "setTabText")):
            if callable(getattr(widget, getter, None)) and callable(getattr(widget, setter, None)):
                count = getattr(widget, "count", None)
                if callable(count):
                    for index in range(count()):
                        _set_text(widget, getter, setter, index)
    for getter, setter in (("toolTip", "setToolTip"), ("statusTip", "setStatusTip"),
                           ("windowTitle", "setWindowTitle"), ("accessibleName", "setAccessibleName"),
                           ("accessibleDescription", "setAccessibleDescription")):
        _set_text(widget, getter, setter)
    for action in widget.actions():
        _set_text(action, "text", "setText")
        _set_text(action, "toolTip", "setToolTip")
    del blocker


def convert_ui():
    from PySide6.QtWidgets import QApplication

    application = QApplication.instance()
    if application is None:
        return
    for widget in application.allWidgets():
        try:
            _convert_widget(widget)
        except (AttributeError, RuntimeError, TypeError):
            continue


def install():
    global _patched, _watcher, _qt_translator
    if _patched:
        convert_ui()
        return
    import app.services.plugins as plugins_module
    import app.ui.disclaimer as disclaimer_module
    import app.ui.i18n as i18n
    from PySide6.QtCore import QEvent, QObject, QTimer, QTranslator
    from PySide6.QtWidgets import QApplication

    original_l = i18n.L
    original_text = plugins_module._i18n_text
    original_disclaimer = disclaimer_module._disclaimer_text

    def japanese_l(chinese, english):
        direct = _PAIRS.get((chinese, english))
        if direct is not None:
            return direct
        for source in (english, chinese):
            translated = translate(source)
            if translated != source:
                return translated
        return original_l(chinese, english)

    def japanese_text(value):
        if isinstance(value, (tuple, list)) and len(value) == 2:
            return japanese_l(str(value[0]), str(value[1]))
        return translate(original_text(value))

    def japanese_disclaimer():
        return _DISCLAIMER

    class JapaneseTranslator(QTranslator):
        def isEmpty(self):
            return False

        def translate(self, context, source_text, disambiguation=None, number=-1):
            return _EXACT.get(source_text, "")

    class TranslationWatcher(QObject):
        def __init__(self, parent):
            super().__init__(parent)
            self.pending = False

        def eventFilter(self, watched, event):
            if event.type() in (QEvent.Show, QEvent.LanguageChange) and not self.pending:
                self.pending = True
                QTimer.singleShot(0, self.refresh)
            return False

        def refresh(self):
            self.pending = False
            if _patched:
                convert_ui()

    _original.update(L=original_l, text=original_text, disclaimer=original_disclaimer)
    i18n.L = japanese_l
    plugins_module._i18n_text = japanese_text
    disclaimer_module._disclaimer_text = japanese_disclaimer
    _swap_refs(original_l, japanese_l)
    _swap_refs(original_text, japanese_text)
    _swap_refs(original_disclaimer, japanese_disclaimer)
    _patched = True
    application = QApplication.instance()
    if application is not None:
        _qt_translator = JapaneseTranslator(application)
        application.installTranslator(_qt_translator)
        _watcher = TranslationWatcher(application)
        application.installEventFilter(_watcher)
    convert_ui()


def uninstall():
    global _patched, _watcher, _qt_translator
    if not _patched:
        return
    import app.services.plugins as plugins_module
    import app.ui.disclaimer as disclaimer_module
    import app.ui.i18n as i18n
    from PySide6.QtCore import QSignalBlocker
    from PySide6.QtWidgets import QApplication

    _patched = False
    application = QApplication.instance()
    if application is not None:
        if _watcher is not None:
            application.removeEventFilter(_watcher)
            _watcher.deleteLater()
        if _qt_translator is not None:
            application.removeTranslator(_qt_translator)
            _qt_translator.deleteLater()
    _watcher = _qt_translator = None
    for module, name, key in ((i18n, "L", "L"), (plugins_module, "_i18n_text", "text"),
                              (disclaimer_module, "_disclaimer_text", "disclaimer")):
        current = getattr(module, name)
        original = _original[key]
        setattr(module, name, original)
        _swap_refs(current, original)
    for widget, changes in list(_changed.items()):
        try:
            blocker = QSignalBlocker(widget)
            for (getter, setter, arguments), (original, translated) in changes.items():
                if getattr(widget, getter)(*arguments) == translated:
                    getattr(widget, setter)(*arguments, original)
            del blocker
        except (AttributeError, RuntimeError, TypeError):
            continue
    _changed.clear()
    _original.clear()


class Plugin(FlowBenchPlugin):
    name = ("日语语言包", "Japanese Language Pack")
    title = "日本語言語パック"
    version = "1.0.13"
    author = "FlowBench"
    description = (
        "将 FlowBench 的界面、对话框和动态提示转换为日语，兼容深浅色主题；启用即生效。",
        "Japanese UI, dialogs and dynamic messages for FlowBench; supports light and dark themes."
    )
    icon = "LANGUAGE"
    category = "ui"

    def on_load(self, ctx):
        from app.services.plugins import plugin_manager

        for record in plugin_manager.records():
            if record.pid in ("russian", "zh_tw") and record.plugin is not None:
                raise RuntimeError("请先停用其他语言包 / Disable other language packs first")
        self._ctx = ctx
        install()

    def on_unload(self):
        uninstall()

    def create_widget(self, parent):
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        from qfluentwidgets import BodyLabel, InfoBar, PrimaryPushButton, SimpleCardWidget, SubtitleLabel

        widget = QWidget(parent)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(36, 24, 36, 24)
        layout.setSpacing(12)
        card = SimpleCardWidget(widget)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 20, 24, 20)
        card_layout.setSpacing(10)
        card_layout.addWidget(SubtitleLabel("日本語言語パック", card))
        for text in (
            "日本語の表示を有効にしました。新しいダイアログや動的な通知も日本語で表示します。",
            "ライト・ダークの両テーマに対応しています。入力内容や接続先、テスト設定は変更しません。",
            "反映されていない表示は、下のボタンで更新できます。元の言語に戻すには、このプラグインを無効にして再起動してください。",
            "ほかの言語パックとは同時に有効にしないでください。"
        ):
            label = BodyLabel(text, card)
            label.setWordWrap(True)
            card_layout.addWidget(label)
        button = PrimaryPushButton("表示を更新", card)

        def refresh():
            convert_ui()
            InfoBar.success("更新しました", "日本語の表示を更新しました。", parent=widget.window(), duration=2500)

        button.clicked.connect(refresh)
        card_layout.addWidget(button)
        layout.addWidget(card)
        layout.addStretch(1)
        return widget
