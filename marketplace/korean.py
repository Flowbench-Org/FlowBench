"""Standalone Korean interface pack for FlowBench.

Import this file from the local plugin page. Enable only one language pack
at a time. Disable the pack and restart to fully restore the host language.
User input, protocol identifiers, settings and theme styles are not changed.
"""

from __future__ import annotations

import re
import sys
import weakref


_RESOURCES = [
    ('승인된 대상 추가: {#0}', '新增授权目标: {#0}', 'Target authorized: {#0}'),
    ('승인된 대상 제거: {#0}', '移除授权目标: {#0}', 'Target authorization removed: {#0}'),
    ('승인된 대상 저장 실패: {#0}', '授权目标保存失败: {#0}', 'Failed to save authorized target: {#0}'),
    ('승인된 대상 제거 저장 실패: {#0}', '授权目标移除保存失败: {#0}', 'Failed to persist target authorization removal: {#0}'),
    ('공개 MQTT 릴레이 (broker.hivemq.com)', '公共 MQTT 中继 (broker.hivemq.com)', 'Public MQTT relay (broker.hivemq.com)'),
    ('{#0}:{#1}에 연결할 수 없습니다', '无法连接到 {#0}:{#1}', 'Cannot connect to {#0}:{#1}'),
    ('수신 대기 실패: {#0}', '监听失败: {#0}', 'Listen failed: {#0}'),
    ('참여됨', '已加入', 'Joined'),
    ('공개 릴레이 서버에 연결하는 중...', '正在连接公共中继服务器...', 'Connecting to public relay server...'),
    ('초대 코드가 유효하지 않거나 인원이 가득 찼습니다', '邀请码无效或已满员', 'Invalid code or room full'),
    ('연결 타임아웃', '连接超时', 'Connection timeout'),
    ('호스트와의 연결이 끊어졌습니다', '与主控断开连接', 'Disconnected from host'),
    ('{#0} 노드의 연결이 끊어졌습니다', '节点 {#0} 已断开', 'Node {#0} disconnected'),
    ('오류: paho-mqtt 라이브러리가 없습니다. pip install paho-mqtt를 실행해 주세요', '错误：缺少 paho-mqtt 库，请运行 pip install paho-mqtt', 'Error: paho-mqtt missing, run: pip install paho-mqtt'),
    ('릴레이 모드 준비 완료, 초대 코드 {#0} ({#1} 경유)', '中继模式已就绪，邀请码 {#0}（通过 {#1}）', 'Relay ready, invite code {#0} (via {#1})'),
    ('릴레이 연결 실패: {#0}', '中继连接失败: {#0}', 'Relay connection failed: {#0}'),
    ('{#0} 노드가 참여했습니다', '节点 {#0} 已加入', 'Node {#0} joined'),
    ('연결 실패: {#0}', '连接失败: {#0}', 'Connection failed: {#0}'),
    ('오류: paho-mqtt 라이브러리가 없습니다', '错误：缺少 paho-mqtt 库', 'Error: paho-mqtt missing'),
    ('참여됨(릴레이 모드)', '已加入（中继模式）', 'Joined (relay mode)'),
    ('참여됨(공개 릴레이 모드)', '已加入（公共中继模式）', 'Joined (public relay mode)'),
    ('릴레이 서버와의 연결이 끊어졌습니다', '与中继服务器断开连接', 'Disconnected from relay server'),
    ('방이 가득 찼습니다', '房间已满', 'Room full'),
    ('초대 코드가 만료되었습니다', '邀请码已过期', 'Invite code expired'),
    ('초대 코드가 유효하지 않습니다', '邀请码无效', 'Invalid invite code'),
    ('참여 실패', '加入失败', 'Join failed'),
    ('참여 실패: {#0}', '加入失败: {#0}', 'Join failed: {#0}'),
    ('{#0} 노드가 나갔습니다', '节点 {#0} 已退出', 'Node {#0} left'),
    ('호스트가 방을 닫았습니다', '主控已关闭房间', 'Host closed the room'),
    ('초대 코드가 유효하지 않거나 방이 가득 찼습니다', '邀请码无效或房间已满', 'Invalid code or room full'),
    ('연결이 거부되었습니다: {#0}', '连接被拒绝: {#0}', 'Connection rejected: {#0}'),
    ('UPnP 게이트웨이를 찾을 수 없습니다', '未发现 UPnP 网关', 'No UPnP gateway found'),
    ('플러그인을 가져왔으나 로드하지 못했습니다. 플러그인 코드를 확인해 주세요', '插件导入但加载失败，请检查插件代码', 'Imported but failed to load; check plugin code'),
    ('플러그인 언로드됨: {#0}', '插件已卸载：{#0}', 'Plugin unloaded: {#0}'),
    ('플러그인 로드됨: {#0}', '插件已加载：{#0}', 'Plugin loaded: {#0}'),
    ('원본 경로가 존재하지 않습니다', '源路径不存在', 'Source path not found'),
    ('유효하지 않은 플러그인 경로입니다', '无效的插件路径', 'Invalid plugin path'),
    ('플러그인 기록을 찾을 수 없습니다', '插件记录未找到', 'Plugin record not found'),
    ('플러그인 가져옴: {#0}', '插件已导入：{#0}', 'Plugin imported: {#0}'),
    ('복사 실패: {#0}', '复制失败：{#0}', 'Copy failed: {#0}'),
    ('플러그인 삭제 실패: {#0} — {#1}', '插件删除失败：{#0} — {#1}', 'Plugin remove failed: {#0} — {#1}'),
    ('플러그인 지표 콜백 실패: {#0}', '插件指标回调失败: {#0}', 'Plugin metrics callback failed: {#0}'),
    ('폴더 플러그인에는 main.py가 포함되어야 합니다', '文件夹插件必须包含 main.py', 'Folder plugin must contain main.py'),
    ('.py 플러그인 파일만 지원합니다', '仅支持 .py 插件文件', 'Only .py plugin files supported'),
    ('플러그인 on_test_start 콜백 실패: {#0}: {#1}', '插件 on_test_start 回调失败: {#0}: {#1}', 'Plugin on_test_start failed: {#0}: {#1}'),
    ('플러그인 on_test_end 콜백 실패: {#0}: {#1}', '插件 on_test_end 回调失败: {#0}: {#1}', 'Plugin on_test_end failed: {#0}: {#1}'),
    ('플러그인 로드 실패: {#0} — {#1}', '插件加载失败：{#0} — {#1}', 'Plugin load failed: {#0} — {#1}'),
    ('새 버전 {#0} 사용 가능', '发现新版本 {#0}', 'New version {#0} available'),
    ('새 버전 사용 가능', '发现新版本', 'Update available'),
    ('새 버전 {#0}', '新版本 {#0}', 'New {#0}'),
    ('릴리스 노트', '更新说明', 'Release Notes'),
    ('‘지금 업데이트’를 클릭하면 앱 내에서 다운로드 및 자동 설치가 진행되며, 완료 후 FlowBench가 자동으로 다시 실행됩니다.', '点“立即更新”将在软件内下载并自动安装，完成后自动重新打开 FlowBench。', 'Update now downloads and installs it, then reopens FlowBench automatically.'),
    ('‘업데이트’를 클릭하면 브라우저에서 GitHub 릴리스 페이지가 열려 설치 패키지를 다운로드할 수 있습니다.', '点“去更新”将在浏览器中打开 GitHub 发布页下载安装包。', 'Click Update to open the GitHub Releases page in your browser.'),
    ('현재 버전은 v{#0}이며, GitHub에 {#1} 버전이 출시되었습니다.\n다운로드 페이지로 이동하시겠습니까?', '当前版本 v{#0}，GitHub 已发布 {#1}。\n是否前往下载更新？', 'Current version v{#0}; {#1} is now on GitHub.\nOpen the download page?'),
    ('이 버전 건너뛰기(이번 업데이트 다시 알리지 않음)', '跳过此版本（不再提示本次更新）', "Skip this version (don't remind me again)"),
    ('업데이트 자동 확인 안 함', '不再自动检查更新', "Don't check for updates automatically"),
    ('업데이트', '去更新', 'Update'),
    ('나중에', '稍后再说', 'Later'),
    ('나중에', '稍后', 'Later'),
    ('지금 업데이트', '立即更新', 'Update now'),
    ('현재 버전은 v{#0}이며, GitHub에 {#1} 버전이 출시되었습니다.\n‘지금 업데이트’를 클릭하면 앱 내에서 다운로드 및 자동 설치가 진행되며, 완료 후 FlowBench가 자동으로 다시 실행됩니다.', '当前版本 v{#0}，GitHub 已发布 {#1}。\n点“立即更新”会在软件内下载并自动安装，完成后自动重新打开 FlowBench。', 'Current version v{#0}; {#1} is now on GitHub.\nUpdate now downloads and installs it, then reopens FlowBench automatically.'),
    ('FlowBench {#0} 다운로드 중', '正在下载 FlowBench {#0}', 'Downloading FlowBench {#0}'),
    ('다운로드 완료, 설치 프로그램을 시작하는 중…', '下载完成，正在启动安装程序…', 'Downloaded. Starting the installer…'),
    ('설치 프로그램을 시작할 수 없습니다', '无法启动安装程序', 'Could not start the installer'),
    ('다시 시도', '重试', 'Retry'),
    ('테스트 실행 중', '测试正在进行', 'A test is running'),
    ('지금 업데이트하면 현재 실행 중인 테스트가 중지됩니다. 지금 업데이트하시겠습니까?\n‘나중에’를 선택하면 설치 파일이 유지되므로 다음 업데이트 시 다시 다운로드할 필요가 없습니다.', '现在更新会停止当前测试。要立即更新吗？\n选“稍后”的话，安装包会保留，下次更新不用重新下载。', 'Updating now stops the running test. Update now?\nIf you choose Later, the download is kept for next time.'),
    ('업데이트 확인 실패', '检查更新失败', 'Update check failed'),
    ('GitHub 요청 횟수가 일시적으로 제한되었습니다. 잠시 후 다시 시도하거나 릴리스 페이지를 열어 확인해 주세요.', 'GitHub 暂时限制了查询次数，请过一会儿再试，或者打开发布页查看。', 'GitHub is limiting requests for now. Try again later, or open the release page.'),
    ('GitHub에 연결할 수 없습니다. 네트워크 또는 프록시 설정을 확인해 주세요.', '连不上 GitHub，请检查网络或代理设置。', 'Could not reach GitHub. Check your network or proxy settings.'),
    ('GitHub에서 예기치 않은 응답을 반환했습니다. 잠시 후 다시 시도해 주세요.', 'GitHub 返回了意外的结果，请稍后再试。', 'GitHub sent an unexpected reply. Try again later.'),
    ('GitHub에 연결할 수 없습니다: {#0}', '无法连接 GitHub：{#0}', 'Cannot reach GitHub: {#0}'),
    ('최신 버전입니다', '已是最新版本', 'Up to date'),
    ('현재 최신 버전(v{#0})을 사용 중입니다.', '当前版本 v{#0}，与 GitHub 最新版本一致。', 'You are on the latest version (v{#0}).'),
    ('FlowBench 릴레이 서버 노드\n\n이 노드는 공개 MQTT 릴레이를 통해 연결되므로 8787 제어 포트를 개방할 필요가 없습니다.\nWindows: windows 폴더로 이동하여 start-agent.cmd를 더블 클릭하여 실행합니다.\nLinux: linux 폴더로 이동하여 requirements.txt를 설치한 뒤 ./start-agent.sh를 실행합니다.\n노드와 로컬 FlowBench 모두 broker.hivemq.com에 접속할 수 있어야 합니다.\n직접 소유하거나 서면 승인을 받은 대상에만 테스트를 실행하세요.', 'FlowBench 中继服务器节点\n\n此节点通过公共 MQTT 中继连接，不需要开放 8787 控制端口。\nWindows：进入 windows 文件夹，双击 start-agent.cmd。\nLinux：进入 linux 文件夹，安装 requirements.txt 后运行 ./start-agent.sh。\n节点和本地 FlowBench 都必须能访问 broker.hivemq.com。\n只对你拥有或取得书面授权的目标执行测试。', 'FlowBench relay server node\n\nThis node connects through the public MQTT relay; port 8787 stays closed.\nWindows: open the windows folder and run start-agent.cmd.\nLinux: open the linux folder, install requirements.txt, then run ./start-agent.sh.\nBoth the node and local FlowBench must be able to reach broker.hivemq.com.\nUse only targets you own or are authorized to test.'),
    ('FlowBench 서버 노드\n\n1. Windows: windows 폴더로 이동하여 agent.json과 FlowBench-Agent.exe를 같은 디렉터리에 두고 start-agent.cmd를 더블 클릭하여 실행합니다.\n2. Linux: linux 폴더로 이동하여 requests를 설치한 뒤 ./start-agent.sh를 실행합니다.\n3. 노드가 온라인 상태가 되면 로컬 부하 테스트 페이지에서 설정을 입력한 다음 서버 노드 페이지로 돌아와 시작을 클릭하세요.\n4. 직접 소유하거나 서면 승인을 받은 대상에만 테스트를 실행하세요.', 'FlowBench 服务器节点\n\n1. Windows：进入 windows 文件夹，把 agent.json 与 FlowBench-Agent.exe 放在同一目录，双击 start-agent.cmd。\n2. Linux：进入 linux 文件夹，安装 requests 后运行 ./start-agent.sh。\n3. 节点上线后，在本地压力测试页填写配置，再回到服务器节点页点击启动。\n4. 只对你拥有或取得书面授权的目标执行测试。', 'FlowBench server node\n\n1. Windows: open the windows folder, keep agent.json beside FlowBench-Agent.exe, then run start-agent.cmd.\n2. Linux: open the linux folder, install requests, then run ./start-agent.sh.\n3. After the node is online, configure the Stress Test page locally and click Start on server.\n4. Use only targets you own or are authorized to test.'),
    ('서버 노드 생성', '生成服务器节点', 'Generate Server Node'),
    ('생성', '生成', 'Generate'),
    ('취소', '取消', 'Cancel'),
    ('노드 정보를 입력한 후 생성을 클릭하세요. 패키지가 아래 위치에 자동으로 저장됩니다.', '输入节点信息后点击生成。安装包会自动保存到下面的位置。', 'Enter the node information and generate it. The bundle will be saved to the location below.'),
    ('예: server-hk-01', '例如 server-hk-01', 'For example, server-hk-01'),
    ('공인 IP 또는 도메인(포트 포함 가능)', '公网 IP 或域名，可带端口', 'Public IP or domain; port optional'),
    ('공개 MQTT 릴레이를 통해 연결합니다. 서버가 외부 인터넷에 접속할 수 있으면 되며, 8787 제어 포트를 개방할 필요가 없습니다.', '通过公共 MQTT 中继连接，服务器只需能够访问外网，无需开放 8787 控制端口。', 'Connect through the public MQTT relay. The server only needs outbound internet access; port 8787 stays closed.'),
    ('찾아보기…', '浏览…', 'Browse…'),
    ('저장 위치 선택', '选择保存位置', 'Choose Save Location'),
    ('ZIP 패키지 (*.zip)', 'ZIP 安装包 (*.zip)', 'ZIP Bundle (*.zip)'),
    ('노드 새로고침', '刷新节点', 'Refresh agents'),
    ('현재 제어 채널에서 온라인 서버 노드 목록을 새로고침합니다.', '从当前控制通道刷新在线服务器节点列表。', 'Refresh online server agents through the current control channel.'),
    ('서버 노드 생성', '生成服务器节点', 'Generate server node'),
    ('기존 Hub, 올인원 Hub 또는 공개 MQTT 릴레이 중에서 선택할 수 있습니다.', '可选择现有 Hub、一体化 Hub 或公共 MQTT 中继。', 'Choose an existing Hub, an all-in-one Hub, or the public MQTT relay.'),
    ('먼저 온라인 노드를 새로고침하세요', '先刷新在线节点', 'Refresh to load agents'),
    ('연결되지 않음', '未连接', 'Not connected'),
    ('(연결된 노드 없음)', '（暂无节点连接）', '(no nodes connected)'),
    ('서버에서 시작', '在服务器启动', 'Start on server'),
    ('서버 작업 중지', '停止服务器任务', 'Stop server job'),
    ('로그 복사', '复制日志', 'Copy Log'),
    ('지우기', '清空', 'Clear'),
    ('(없음)', '（暂无）', '(empty)'),
    ('복사됨', '已复制', 'Copied'),
    ('로그 {#0}개 항목을 복사했습니다', '已复制 {#0} 条日志', 'Copied {#0} log entries'),
    ('서버 노드 작업 실패', '服务器节点操作失败', 'Server-agent operation failed'),
    ('연결 방식', '连接方式', 'Connection'),
    ('Hub 직접 연결(자체 호스팅 또는 기존 Hub)', 'Hub 直连（自建或现有 Hub）', 'Direct Hub (self-hosted or existing)'),
    ('공개 MQTT 릴레이(제어 포트 개방 불필요)', '公共 MQTT 中继（免开放控制端口）', 'Public MQTT relay (no inbound control port)'),
    ('노드 이름', '节点名称', 'Node name'),
    ('기존 Hub에 새 노드를 추가합니다: {#0}', '将向现有 Hub 追加节点：{#0}', 'A new node will be added to the existing Hub: {#0}'),
    ('Hub가 구성되지 않은 경우 HTTPS 제어 Hub와 노드가 자동으로 생성되며, 서버에서 TCP 8787 포트를 허용해야 합니다.', '未配置 Hub 时会自动生成 HTTPS 控制端和节点，服务器需放行 TCP 8787。', 'Without a configured Hub, an HTTPS control Hub and node are generated automatically; open TCP 8787 on the server.'),
    ('서버 주소', '服务器地址', 'Server address'),
    ('저장 위치', '保存位置', 'Save location'),
    ('서버 노드', '服务器节点', 'Server Agents'),
    ('서버 노드는 부하 테스트 페이지의 현재 설정을 사용하며, 노드 생성 시 자체 호스팅 Hub 또는 공개 MQTT 릴레이를 선택할 수 있습니다.', '服务器节点使用压力测试页当前配置；生成节点时可选择自建 Hub 或公共 MQTT 中继。', 'Server nodes use the current Stress Test page configuration; choose a self-hosted Hub or the public MQTT relay when generating a node.'),
    ('노드 제어', '节点控制', 'Agent Control'),
    ('제어 URL', '控制地址', 'Control URL'),
    ('제어 토큰', '控制令牌', 'Controller token'),
    ('서버 노드', '服务器节点', 'Server agent'),
    ('노드 상태', '节点状态', 'Node Status'),
    ('누적 요청', '累计请求', 'Total Requests'),
    ('누적 성공', '累计成功', 'Total Success'),
    ('실시간 QPS', '实时 QPS', 'Live QPS'),
    ('총 전송 트래픽', '总发送流量', 'Total Sent Traffic'),
    ('노드 상태 및 작업 결과', '节点状态和操作结果', 'Agent status and operation results'),
    ('제어 URL과 제어 토큰을 입력해 주세요', '请填写控制地址和控制令牌', 'Enter the control URL and controller token'),
    ('노드 이름을 입력해 주세요', '请填写节点名称', 'Enter a node name'),
    ('저장 위치를 입력해 주세요', '请填写保存位置', 'Enter a save location'),
    ('서버 공인 IP 또는 도메인을 입력해 주세요', '请填写服务器公网 IP 或域名', 'Enter the server public IP or domain'),
    ('서버 주소는 IP 또는 도메인이어야 합니다', '服务器地址必须是 IP 或域名', 'Server address must be an IP or domain'),
    ('포트는 1–65535 범위여야 합니다', '端口必须在 1–65535', 'Port must be 1-65535'),
    ('설치된 프로그램에 서버 파일이 누락되었습니다. 메인 앱을 다시 빌드해 주세요.', '安装包缺少服务端文件，请重新构建主程序。', 'The installed app is missing server payload files; rebuild the main app.'),
    ('FlowBench 올인원 서버 노드\n\n제어 URL: {#0}\n\nWindows: 압축 해제 후 windows 폴더로 이동하여 start-all.cmd를 관리자 권한으로 실행하고 방화벽에서 TCP 8787 포트를 허용합니다.\nLinux 스크립트는 Hub 상태 확인을 통과한 후 Agent를 시작합니다.\nLinux: 압축 해제 후 linux 폴더로 이동하여 chmod +x start-all.sh && ./start-all.sh를 실행하고 TCP 8787 포트를 개방합니다.\n시작이 완료되면 로컬 GUI의 서버 노드 페이지에서 노드 새로고침을 클릭하세요.\n로컬에 .ca.pem 인증서 파일도 함께 생성됩니다. GUI가 제어 서버에 연결하는 데 필요하므로 삭제하지 마세요.\n이 패키지는 무작위 자체 서명 인증서를 사용하며, 사용자 본인의 서버 제어 플레인 전용입니다.\n직접 소유하거나 서면 승인을 받은 대상에만 테스트를 실행하세요.', 'FlowBench 一体化服务器节点\n\n控制地址：{#0}\n\nWindows：解压后进入 windows，右键以管理员运行 start-all.cmd，并允许防火墙端口 8787。\nLinux 脚本会等待 Hub 健康检查通过后再启动 Agent。\nLinux：解压后进入 linux，执行 chmod +x start-all.sh && ./start-all.sh，并放行 TCP 8787。\n启动完成后，在本地 GUI 服务器节点页点击刷新节点。\n本地会同时生成 .ca.pem 证书文件；不要删除它，GUI 需要它连接控制端。\n这个包使用随机自签名证书，仅用于你自己的服务器控制面。\n只对你拥有或取得书面授权的目标执行测试。', 'FlowBench all-in-one server node\n\nControl URL: {#0}\n\nWindows: extract, open windows, run start-all.cmd as administrator, and allow TCP 8787.\nLinux: extract, open linux, run chmod +x start-all.sh && ./start-all.sh, and open TCP 8787. The script waits for the Hub health check before starting the Agent.\nAfter it starts, click Refresh agents in the local GUI.\nA .ca.pem certificate is generated beside the ZIP; keep it because the GUI needs it to connect.\nThis package uses a random self-signed certificate for your own control plane only.\nUse only targets you own or are authorized to test.'),
    ('설치된 프로그램에 Agent 파일이 누락되었습니다. 메인 앱을 다시 빌드해 주세요.', '安装包缺少 Agent 文件，请重新构建主程序。', 'The installed app is missing agent payload files; rebuild the main app.'),
    ('먼저 부하 테스트 페이지의 대상 주소를 수정해 주세요', '请先修正压力测试页的目标地址', 'Fix the target address on the Stress Test page first'),
    ('먼저 부하 테스트 페이지에서 대상을 입력해 주세요', '请先在压力测试页填写目标', 'Set the target on the Stress Test page first'),
    ('높은 요청 속도 재확인', '高请求速率二次确认', 'High Rate Confirmation'),
    ('서버 노드가 부하 테스트 페이지의 설정으로 {#0}에 최대 {#1} QPS를 전송합니다.\n대상이 승인되었으며 이 요청 속도를 감당할 수 있는지 다시 한번 확인해 주세요.', '服务器节点将使用压力测试页配置向 {#0} 发送最高 {#1} QPS。\n请再次确认目标已获授权且能够承受该速率。', 'The server agent will use the Stress page configuration against {#0}, up to {#1} QPS.\nConfirm that the target is authorized and can handle this rate.'),
    ('요청 헤더는 JSON 객체여야 합니다', '请求头必须是 JSON 对象', 'Headers must be a JSON object'),
    ('먼저 새로고침한 뒤 노드를 선택해 주세요', '请先刷新并选择节点', 'Refresh and select an agent first'),
    ('먼저 노드를 선택해 주세요', '请先选择节点', 'Select an agent first'),
    ('노드 {#0}개 로드됨', '已加载 {#0} 个节点', 'Loaded {#0} agent(s)'),
    ('노드 목록을 새로고침했습니다(총 {#0}개 노드).', '已刷新节点列表，共 {#0} 个节点。', 'Agent list refreshed: {#0} agent(s).'),
    ('{#0}개 선택됨', '已选择 {#0} 个', '{#0} selected'),
    (' · {#0}/{#1} 표시 중', ' · 显示 {#0}/{#1}', ' · showing {#0}/{#1}'),
    ('서버 {#0}개 선택됨…', '已选 {#0} 个服务器…', '{#0} servers selected…'),
    ('노드 {#0}개 선택됨', '已选择 {#0} 个节点', '{#0} agent(s) selected'),
    ('서버 노드 {#0}개를 선택했습니다.', '已选择 {#0} 个服务器节点。', 'Selected {#0} server agent(s).'),
    ('{#0} 노드 {#1} 실패: {#2}', '节点 {#0} {#1}失败：{#2}', 'Agent {#0} failed to {#1}: {#2}'),
    ('{#0}개 노드에 {#1} 명령을 전송했습니다({#2}개 실패).', '已向 {#0} 个节点发送{#1}命令，失败 {#2} 个。', 'Sent {#1} command to {#0} agent(s); {#2} failed.'),
    ('{#0}개 성공, {#1}개 실패.', '成功 {#0} 个，失败 {#1} 个。', '{#0} succeeded, {#1} failed.'),
    ('{#0} 명령을 성공적으로 실행한 노드가 없습니다.', '没有节点成功执行{#0}命令。', 'No agent accepted the {#0} command.'),
    ('{#0}개 노드에 {#1} 명령을 전송했습니다.', '已向 {#0} 个节点发送{#1}命令。', 'Sent the {#1} command to {#0} agent(s).'),
    ('단일 인스턴스 서버 시작 실패: {#0}', '单实例服务器启动失败: {#0}', 'Single-instance server failed to start: {#0}'),
    ('FlowBench가 시작되었습니다.', 'FlowBench 启动。', 'FlowBench started.'),
    ('사용자가 면책 조항에 동의했습니다.', '用户已同意免责声明。', 'Disclaimer accepted.'),
    ('사용자가 면책 조항에 동의하지 않아 프로그램을 종료합니다.', '用户未同意免责声明，程序退出。', 'Disclaimer not accepted; exiting.'),
    ('로그 없음', '暂无日志', 'No log'),
    ('현재 복사할 로그가 없습니다', '当前没有可复制的日志', 'There is no log to copy'),
    ('{#0} 대상이 승인되지 않아 서버 작업이 차단되었습니다', '目标 {#0} 未授权，服务器任务已阻止', 'Target {#0} is not authorized; server job blocked'),
    ('{#0} 대상의 승인 기록을 저장할 수 없습니다: {#1}', '无法保存目标 {#0} 的授权记录：{#1}', 'Could not save authorization for {#0}: {#1}'),
    ('높은 요청 속도가 확인되지 않아 서버 작업이 취소되었습니다', '高速率未确认，服务器任务已取消', 'High rate not confirmed; server job cancelled'),
    ('요청 헤더는 유효한 JSON 형식이어야 합니다', '请求头须为合法 JSON', 'Headers must be valid JSON'),
    ('온라인', '在线', 'online'),
    ('오프라인', '离线', 'offline'),
    ('서버 노드 상태 새로고침이 복구되었습니다.', '服务器节点状态恢复刷新。', 'Server-agent status polling recovered.'),
    ('노드 패키지가 생성되었습니다: {#0}', '节点安装包已生成：{#0}', 'Node bundle generated: {#0}'),
    ('노드 생성 완료', '节点已生成', 'Node generated'),
    ('압축을 해제한 후 해당하는 폴더를 서버에 복사하면 됩니다.', '解压后把对应目录复制到服务器即可。', 'Extract it and copy the matching folder to the server.'),
    ('전송됨', '已发送', 'Sent'),
    ('제어 채널로 명령을 전송했습니다', '命令已发送到控制通道', 'Command sent to the control channel'),
    ('서버 노드 선택', '选择服务器节点', 'Select Server Agents'),
    ('선택 적용', '应用选择', 'Apply selection'),
    ('모두 선택', '全选', 'Select all'),
    ('작업을 실행할 서버 선택', '选择要执行任务的服务器', 'Choose servers for this task'),
    ('하나, 여러 개 또는 모든 서버를 선택할 수 있습니다. 오프라인 노드도 대기열에 유지되어 온라인 상태가 되면 실행됩니다.', '可以选择一个、多个或全部服务器。离线节点也可以保留在队列中，待上线后执行。', 'Select one, several, or all servers. Offline nodes can stay queued and run when they come online.'),
    ('먼저 서버 노드 목록을 새로고침해 주세요', '请先刷新服务器节点列表', 'Refresh the server list first'),
    ('서버 다중 선택…', '多选服务器…', 'Select servers…'),
    ('패널을 열어 동일한 작업을 실행할 여러 서버를 선택합니다.', '打开面板选择多个服务器执行同一个任务。', 'Open a panel to select multiple servers for the same task.'),
    ('패널을 열어 동일한 작업을 실행할 하나 이상의 서버를 검색하고 선택합니다.', '打开面板搜索并选择一个或多个服务器执行同一个任务。', 'Open a panel to search and select one or more servers for the same task.'),
    ('이름, ID, 호스트 이름 또는 상태 검색(예: hk 온라인)', '搜索名称、ID、主机名或状态（如 hk 在线）', 'Search name, ID, hostname or status (e.g. hk online)'),
    ('현재 검색 결과의 모든 서버 선택', '选中当前搜索结果中的全部服务器', 'Select every server in the current search results'),
    ('현재 검색 결과의 서버 선택 해제', '取消当前搜索结果中的选择', 'Unselect the servers in the current search results'),
    ('일치하는 서버가 없습니다', '没有匹配的服务器', 'No matching servers'),
    ('알 수 없는 OS', '未知系统', 'Unknown OS'),
    ('서버 노드 선택을 지웠습니다.', '已清空服务器节点选择。', 'Cleared server-agent selection.'),
    ('먼저 새로고침한 뒤 서버 노드를 선택해 주세요', '请先刷新并选择服务器节点', 'Refresh and select at least one server agent first'),
    ('먼저 서버 노드를 선택해 주세요', '请先选择服务器节点', 'Select at least one server agent first'),
    ('시작', '启动', 'start'),
    ('중지', '停止', 'stop'),
    ('일괄 작업 일부 완료', '批量操作部分完成', 'Batch operation partially completed'),
    ('일괄 작업 실패', '批量操作失败', 'Batch operation failed'),
    ('일괄 작업 전송됨', '批量操作已发送', 'Batch operation sent'),
    ('데이터 대기 중', '等待数据', 'waiting for data'),
    ('유휴', '空闲', 'idle'),
    ('준비됨', '就绪', 'ready'),
    ('시작 중', '启动中', 'starting'),
    ('실행 중', '运行中', 'running'),
    ('중지 중', '停止中', 'stopping'),
    ('완료', '完成', 'completed'),
    ('오류', '错误', 'error'),
    ('서버 노드 {#0} 부하 테스트 완료: 총 요청 {#1}  성공 {#2}  실패 {#3}  전송 {#4}', '服务器节点 {#0} 压测完成：总请求 {#1}  成功 {#2}  失败 {#3}  发送 {#4}', 'Server node {#0} finished: total {#1}  success {#2}  failed {#3}  sent {#4}'),
    ('릴레이 노드 패키지가 생성되었습니다. 서버에서 제어 포트를 개방할 필요가 없습니다. 릴레이 주소: {#0}', '中继节点包已生成。服务器无需开放控制端口；中继地址：{#0}', 'Relay node bundle generated. No inbound control port is needed; relay: {#0}'),
    ('올인원 패키지가 생성되었습니다. 서버에 복사하여 start-all을 실행한 후 로컬 제어 URL: {#0}', '一体化包已生成。复制到服务器运行 start-all 后，本地控制地址：{#0}', 'All-in-one bundle generated. Run start-all on the server; local control URL: {#0}'),
    ('잠시만 기다려 주세요...', '请稍候...', 'Please wait...'),
    ('공개 MQTT 릴레이 (broker.hivemq.com)', '公共 MQTT 中继 (broker.hivemq.com)', 'public MQTT relay (broker.hivemq.com)'),
    ('초대 코드 생성', '生成邀请码', 'Generate Invite'),
    ('LAN 주소 복사', '复制局域网地址', 'Copy LAN Address'),
    ('관리자 권한으로 다시 시작하여 방화벽 허용', '以管理员重启并放行防火墙', 'Restart as admin to open firewall'),
    ('시작 브로드캐스트(부하 테스트 설정 사용)', '广播开始（使用压测页配置）', 'Broadcast Start (uses Stress config)'),
    ('중지 브로드캐스트', '广播停止', 'Broadcast Stop'),
    ('호스트 주소(LAN IP, 포트 포함 가능)', '主控地址（局域网 IP，可带端口）', 'Host address (LAN IP, port optional)'),
    ('192.168.1.100:50505', '192.168.1.100:50505', '192.168.1.100:50505'),
    ('참여', '加入', 'Join'),
    ('나가기', '退出', 'Leave'),
    ('협업 초대 코드 생성', '生成协同邀请码', 'Collab invite generated'),
    ('LAN 주소: {#0}  ← LAN 노드 연결용', '局域网地址：{#0}  ← 内网节点连这个', 'LAN address: {#0}  ← for LAN nodes'),
    ('초대 코드 {#0}을(를) 클립보드에 복사했습니다', '邀请码 {#0} 已复制到剪贴板', 'Invite code {#0} copied to clipboard'),
    ('시작 브로드캐스트 완료: {#0}://{#1}:{#2}', '已广播开始: {#0}://{#1}:{#2}', 'Start broadcast: {#0}://{#1}:{#2}'),
    ('모바일에서 시작 브로드캐스트: {#0}://{#1}:{#2}', '手机端已广播开始: {#0}://{#1}:{#2}', 'Start broadcast from mobile: {#0}://{#1}:{#2}'),
    ('모바일에서 중지 브로드캐스트', '手机端已广播停止', 'Stop broadcast from mobile'),
    ('모바일에서 협업 방을 닫았습니다', '手机端已关闭协同房间', 'Collab room closed from mobile'),
    ('협업 시작 브로드캐스트', '广播协同开始', 'Collab start broadcast'),
    ('연결 중...', '正在连接...', 'Connecting...'),
    ('나감', '已退出', 'Left'),
    ('호스트 명령을 수신하여 부하 테스트를 시작합니다', '收到主控指令，开始压测', 'Received host command; starting'),
    ('부하 테스트 엔진이 원격 시작 요청을 거부했습니다', '压测引擎拒绝了远程启动请求', 'The stress engine rejected the remote start request'),
    ('호스트 명령을 수신하여 부하 테스트를 중지합니다', '收到主控指令，停止压测', 'Received host command; stopping'),
    ('부하 테스트 완료: 총 요청 {#0}  성공 {#1}  실패 {#2}  전송 {#3}', '压测完成：总请求 {#0}  成功 {#1}  失败 {#2}  发送 {#3}', 'Test completed: total {#0}  success {#1}  failed {#2}  sent {#3}'),
    ('협업 로그 {#0}건을 복사했습니다', '已复制 {#0} 条协同日志', 'Copied {#0} collaborative log entries'),
    ('협업 테스트', '协同测试', 'Collaborative Testing'),
    ('릴레이(WAN 권장)', '中继（外网推荐）', 'Relay (WAN)'),
    ('직접 연결(LAN)', '直连（局域网）', 'Direct (LAN)'),
    ('협업 호스팅', '发起协同', 'Host a Session'),
    ('최대 노드 수', '最大节点数', 'Max Nodes'),
    ('협업 참여', '加入协同', 'Join a Session'),
    ('초대 코드', '邀请码', 'Invite Code'),
    ('💡 초대 코드는 생성 후 5분간 유효합니다. 유효 시간 내에 참여해 주세요', '💡 邀请码生成后 5 分钟内有效，请在有效期内加入', '💡 Invite code is valid for 5 minutes after generation; join within that window'),
    ('노드 이름', '节点名称', 'Node Name'),
    ('협업 로그', '协同日志', 'Collab Log'),
    ('릴레이 모드: {#0}을(를) 통해 중계되며, 서버 배포나 공인 IP 없이 WAN 노드의 참여를 지원합니다.', '中继模式：通过 {#0} 中转，支持外网节点加入，无需部署服务器、无需公网 IP。', '中继模式：通过 {#0} 中转，支持外网节点加入，无需部署服务器、无需公网 IP。'),
    ('릴레이 모드: 공개 MQTT 브로커를 통해 중계되며, 별도의 서버 설정 없이 WAN 노드의 참여를 지원합니다.', 'Relay mode: routed via public MQTT broker, WAN nodes supported, no server setup needed.', 'Relay mode: routed via public MQTT broker, WAN nodes supported, no server setup needed.'),
    ('직접 연결 모드: 노드가 호스트와 동일한 LAN에 있어야 합니다.', '直连模式：节点需与主控在同一局域网。', 'Direct mode: nodes must be on the same LAN as the host.'),
    ('릴레이 모드: {#0}을(를) 통해 호스트에 자동으로 연결됩니다. 호스트 주소를 입력할 필요 없이 초대 코드만 입력하면 됩니다.', '中继模式：自动通过 {#0} 连接主控，只需输入邀请码，无需填写主控地址。', '中继模式：自动通过 {#0} 连接主控，只需输入邀请码，无需填写主控地址。'),
    ('릴레이 모드: 공개 MQTT 브로커를 통해 자동으로 연결되므로 초대 코드만 입력하면 됩니다.', 'Relay mode: auto-connect via public MQTT broker, only the invite code is needed.', 'Relay mode: auto-connect via public MQTT broker, only the invite code is needed.'),
    ('직접 연결 모드: 호스트의 LAN IP 주소를 입력해 주세요.', '直连模式：请填写主控的局域网 IP 地址。', "Direct mode: enter the host's LAN IP address."),
    ('연결 모드가 {#0}(으)로 전환되었습니다. 새 모드에 맞춰 초대 코드를 자동으로 다시 생성하는 중…', '连接模式已切换为{#0}，正在按新模式自动重新生成邀请码…', 'Connection mode switched to {#0}; regenerating invite automatically...'),
    ('초대 코드 생성 실패', '生成邀请码失败', 'Invite generation failed'),
    ('협업 포트를 열 수 없습니다. 포트가 이미 사용 중인지 확인해 주세요.', '无法监听协同端口，请检查端口是否被占用。', 'The collaboration port could not be opened; check whether it is already in use.'),
    ('초대 코드 {#0}이(가) 생성되었습니다(릴레이 모드, {#1} 경유)', '已生成邀请码 {#0}（中继模式，通过 {#1} 中转）', 'Invite generated: {#0} (relay via {#1})'),
    ('초대 코드가 생성되었습니다(LAN 직접 연결 모드)', '已生成邀请码（局域网直连模式）', 'Invite generated (LAN direct mode)'),
    ('릴레이 서버 연결 시간이 초과되었습니다. 네트워크를 확인한 후 다시 시도해 주세요', '连接中继服务器超时，请检查网络后重试', 'Relay connection timed out; check your network and retry'),
    ('WAN 주소(UPnP 자동 매핑됨): {#0}  ← WAN 노드 연결용', '外网地址（UPnP 已自动映射）：{#0}  ← 外网节点连这个', 'WAN address (UPnP auto-mapped): {#0}  ← for WAN nodes'),
    ('방화벽: TCP {#0} 허용됨', '防火墙：已放行 TCP {#0}', 'Firewall: TCP {#0} allowed'),
    ('방화벽: TCP {#0}이(가) 아직 허용되지 않았습니다. 아래 버튼을 클릭하여 관리자 권한으로 다시 시작하면 자동으로 허용됩니다', '防火墙：尚未放行 TCP {#0}，点击下方按钮以管理员身份重启后自动放行', 'Firewall: TCP {#0} not allowed yet; click the button below to elevate'),
    ('초대 코드 만료됨', '邀请码已失效', 'Invite code expired'),
    ('이 초대 코드는 만료되어 새 노드가 참여할 수 없습니다. 새 노드를 초대하려면 초대 코드를 다시 생성해 주세요.', '该邀请码已过期，新节点无法使用它加入。如需邀请新节点，请重新生成邀请码。', 'This invite code has expired; new nodes can no longer join with it. Generate a new invite to add nodes.'),
    ('온라인 노드 없음', '暂无在线节点', 'No Online Nodes'),
    ('시작 명령을 브로드캐스트하기 전에 최소 1개 이상의 노드가 참여할 때까지 기다려 주세요.', '请等待至少一个节点加入后再广播开始指令。', 'Wait for at least one node to join before broadcasting a start command.'),
    ('매개변수 오류', '参数错误', 'Invalid input'),
    ('먼저 부하 테스트 페이지에서 대상을 입력해 주세요', '请先在压测页填写目标', 'Set the target on the Stress page first'),
    ('협업 테스트 시작을 브로드캐스트합니다: 노드당 요청 속도 상한 {#0} QPS, 현재 온라인 노드 {#1}개(동일 대상에 총 약 {#2} QPS 동시 요청).\n대상에 대한 승인을 보유하고 있으며 대상이 이 속도를 감당할 수 있는지 다시 한 번 확인해 주세요.', '协同测试将广播开始：每个节点速率上限 {#0} QPS，当前在线 {#1} 个节点（合计约 {#2} QPS 同时压向同一目标）。\n请再次确认您拥有目标授权，且目标可承受该速率。', 'Collab test will broadcast: rate cap {#0} QPS per node, {#1} node(s) online (~{#2} QPS combined against the same target).\nConfirm again that the target is authorized and can handle this rate.'),
    ('요청 헤더 형식 오류', '请求头格式错误', 'Invalid headers'),
    ('요청 헤더는 JSON 객체여야 합니다. 예: {"User-Agent": "FlowBench"}', '请求头必须是 JSON 对象，例如 {"User-Agent": "FlowBench"}', 'Headers must be a JSON object, for example {"User-Agent": "FlowBench"}'),
    ('초대 코드를 입력해 주세요', '请填写邀请码', 'Invite code required'),
    ('호스트 주소를 입력해 주세요', '请填写主控地址', 'Host address required'),
    ('참여 완료, 초대 코드 {#0}', '已加入，邀请码 {#0}', 'Joined with code {#0}'),
    ('협업 참여: code={#0}', '加入协同: code={#0}', 'Joined collab: code={#0}'),
    ('부하 테스트 시작 중...', '正在启动压测...', 'Starting stress test...'),
    ('워커 스레드 {#0}개 생성 중', '正在创建 {#0} 个 worker 线程', 'Creating {#0} worker threads'),
    ('호스트 구성은 객체여야 합니다', '主控配置必须是对象', 'Host configuration must be an object'),
    ('이 노드에서 지원하지 않는 프로토콜입니다: {#0}', '节点不支持协议：{#0}', 'Protocol is not available on this node: {#0}'),
    ('대상 주소가 누락되었습니다', '缺少目标地址', 'Target address is missing'),
    ('대상 주소가 너무 깁니다', '目标地址过长', 'Target address is too long'),
    ('대상 주소가 유효하지 않습니다', '目标地址无效', 'Target address is invalid'),
    ('요청 헤더 개수 또는 크기가 제한을 초과했습니다', '请求头数量或大小超出限制', 'Headers exceed the count or size limit'),
    ('시작 실패', '启动失败', 'Start failed'),
    ('복사할 협업 로그가 없습니다', '当前没有可复制的协同日志', 'There is no collaborative log to copy'),
    ('릴레이 서버에 연결 중...', '正在连接中继服务器...', 'Connecting to relay server...'),
    ('잠시 기다려 주세요', '请稍候', 'Please wait'),
    ('WAN 주소(IPv6, 포트 매핑 없이 직접 연결 가능): {#0}  ← WAN 노드 연결용', '外网地址（IPv6，无需端口映射，直连可用）：{#0}  ← 外网节点连这个', 'WAN address (IPv6, no port mapping needed): {#0}  ← for WAN nodes'),
    ('방화벽을 허용하기 위해 관리자 권한으로 다시 시작을 요청하는 중입니다.', '请求管理员权限重启以放行防火墙。', 'Requesting admin restart to open firewall.'),
    ('관리자 권한 없음', '未授权', 'Not elevated'),
    ('UAC 권한 요청을 거부하여 방화벽을 허용할 수 없습니다', '您拒绝了 UAC 授权，防火墙未能放行', 'UAC denied; firewall not opened'),
    ('실패', '失败', 'Failed'),
    ('취소됨', '已取消', 'Cancelled'),
    ('대상 {#0}이(가) 승인되지 않아 테스트가 차단되었습니다', '目标 {#0} 未授权，测试已阻止', 'Target {#0} not authorized; test blocked'),
    ('승인 저장 실패', '授权保存失败', 'Authorization Save Failed'),
    ('높은 요청 속도가 확인되지 않아 브로드캐스트가 취소되었습니다', '高速率未确认，广播已取消', 'High rate not confirmed; broadcast cancelled'),
    ('호스트에 연결 중...', '正在连接主控...', 'Connecting to host...'),
    ('구성 형식 오류', '配置格式错误', 'Malformed configuration'),
    ('잘못된 호스트 구성을 거부했습니다: {#0}', '已拒绝无效的主控配置：{#0}', 'Rejected invalid host configuration: {#0}'),
    ('잘못된 협업 시작 구성을 거부했습니다: {#0}', '拒绝无效协同启动配置：{#0}', 'Rejected invalid collab start configuration: {#0}'),
    ('잘못된 시작 명령', '启动指令无效', 'Invalid Start Command'),
    ('매개변수 {#0}은(는) 유효한 정수가 아닙니다', '参数 {#0} 不是有效整数', 'Parameter {#0} is not a valid integer'),
    ('매개변수 {#0}이(가) 허용 범위 {#1}–{#2}을(를) 벗어났습니다', '参数 {#0} 超出允许范围 {#1}–{#2}', 'Parameter {#0} is outside the allowed range {#1}–{#2}'),
    ('중지 중...', '正在停止...', 'Stopping...'),
    ('워커 스레드 종료 대기 중', '等待 worker 线程退出', 'Waiting for worker threads to exit'),
    ('⏱ 초대 코드 남은 유효 시간: {#0}분 {#1}초(이미 참여한 노드는 영향을 받지 않으며, 만료 후 새 노드는 참여할 수 없습니다)', '⏱ 邀请码有效期：{#0}分{#1}秒（已加入节点不受影响，过期后新节点无法加入）', '⏱ Invite code expires in: {#0}m {#1}s (joined nodes stay connected; new nodes cannot join after expiry)'),
    ('⏱ 초대 코드가 만료되었습니다(이미 참여한 노드는 영향을 받지 않으며, 새 노드는 참여할 수 없습니다)', '⏱ 邀请码已过期（已加入节点不受影响，新节点无法加入）', '⏱ Invite code expired (joined nodes stay connected; new nodes cannot join)'),
    ('중지 브로드캐스트 완료', '已广播停止', 'Stop broadcast'),
    ('공인 IP: {#0}(IPv4, 공유기에서 TCP {#1} 포트를 이 PC로 포워딩하거나 릴레이 모드를 사용하세요)', '公网 IP：{#0}（IPv4，需在路由器转发 TCP {#1} 到本机，或使用中继模式）', 'Public IP: {#0} (IPv4; forward TCP {#1} on router, or use Relay mode)'),
    ('공인 IP를 감지할 수 없습니다(릴레이 모드로 전환하는 것을 권장합니다)', '无法探测公网 IP（建议切换到中继模式）', 'Cannot detect public IP (consider switching to Relay mode)'),
    ('노드 {#0} 부하 테스트 완료: 총 요청 {#1}  성공 {#2}  실패 {#3}  전송 {#4}', '节点 {#0} 压测完成：总请求 {#1}  成功 {#2}  失败 {#3}  发送 {#4}', 'Node {#0} finished: total {#1}  success {#2}  failed {#3}  sent {#4}'),
    ('대기 중...', '等待中...', 'waiting...'),
    ('CPU %', 'CPU %', 'CPU %'),
    ('메모리 %', '内存 %', 'Memory %'),
    ('승인된 네트워크 부하 테스트 및 성능 모니터링 도구', '合法授权网络压力测试与性能监控工具', 'Authorized Network Stress Testing & Performance Monitoring'),
    ('빠른 시작', '快速开始', 'Quick Start'),
    ('대상 구성 → 승인 확인 → 테스트 시작', '配置目标 → 确认授权 → 开始测试', 'Configure target → Confirm authorization → Start'),
    ('부하 테스트 시작', '开始压力测试', 'Start Stress Test'),
    ('최근 테스트', '最近测试', 'Recent Test'),
    ('아직 테스트 기록이 없습니다', '尚无测试记录', 'No test has been run yet'),
    ('부하 테스트 보기', '查看压力测试', 'View Stress Test'),
    ('CPU 사용률', 'CPU 使用率', 'CPU Usage'),
    ('메모리 사용률', '内存使用率', 'Memory Usage'),
    ('다운로드 속도', '下行速率', 'Download'),
    ('업로드 속도', '上行速率', 'Upload'),
    ('시스템 리소스 추이', '系统资源趋势', 'System Resource Trend'),
    ('현재 테스트', '当前测试', 'Current Test'),
    ('시작 중, 실시간 데이터 대기 중...', '正在启动，等待实时数据...', 'Starting, waiting for live data...'),
    ('중지 중, 요약 결과 대기 중...', '正在停止，等待汇总结果...', 'Stopping, waiting for summary...'),
    ('최근 결과', '最近结果', 'Latest Result'),
    ('완료됨 · 오류율 {#0}% · 평균 {#1} ms · P99 {#2} ms', '已完成 · 错误率 {#0}% · 平均 {#1} ms · P99 {#2} ms', 'Completed · {#0}% errors · {#1} ms avg · P99 {#2} ms'),
    ('{#0}% 사용 가능', '剩余 {#0}% 可用', '{#0}% available'),
    ('{#0} / {#1} GB  {#2} GB 여유', '{#0} / {#1} GB  剩余 {#2} GB', '{#0} / {#1} GB  {#2} GB free'),
    ('{#0}개 대상 · 진행률 {#1}% · QPS {#2} · 성공 {#3} / 실패 {#4}', '{#0} 个目标 · 进度 {#1}% · QPS {#2} · 成功 {#3} / 失败 {#4}', '{#0} target(s) · {#1}% · {#2} QPS · {#3} ok / {#4} failed'),
    ('{#0}% · QPS {#1} · 성공 {#2} / 실패 {#3}', '进度 {#0}% · QPS {#1} · 成功 {#2} / 失败 {#3}', '{#0}% · {#1} QPS · {#2} ok / {#3} failed'),
    ('면책 조항 및 이용 약관', '免责声明与使用条款', 'Disclaimer & Terms of Use'),
    ('위 모든 조항을 확인했으며 이에 동의합니다', '我已知晓并同意以上全部条款', 'I have read and agree to all terms above'),
    ('동의', '接受', 'Accept'),
    ('종료', '退出', 'Exit'),
    ('대상 승인 확인', '目标授权确认', 'Target Authorization'),
    ('대상: {#0}', '目标：{#0}', 'Target: {#0}'),
    ('이 대상을 소유하고 있거나 소유자로부터 서면 승인을 받았음을 확인합니다', '我确认拥有该目标，或已获得目标所有者的书面授权', 'I own this target or have written authorization from its owner'),
    ('무단 부하 테스트가 불법 행위임을 이해하며 모든 법적 책임을 감수합니다', '我理解未授权压测属违法行为，并愿意承担全部法律责任', 'I understand unauthorized stress testing is illegal and I accept full liability'),
    ('승인 사유(필수, 예: 자체 서버 / 계약 번호 등)', '授权说明（必填，如：自有服务器 / 合同编号等）', 'Authorization note (required, e.g. own server / contract no.)'),
    ('승인 확인', '确认授权', 'Confirm'),
    ('홈', '主页', 'Home'),
    ('부하 테스트', '压力测试', 'Stress Test'),
    ('협업 테스트', '协同测试', 'Collaborative'),
    ('모니터', '监控面板', 'Monitor'),
    ('모니터링 대상', '监控对象', 'Source'),
    ('이 PC', '本机', 'This PC'),
    ("이 PC 또는 특정 서버 노드 중 모니터링할 대상을 선택합니다. 서버 노드 목록은 '서버 노드' 페이지의 제어 채널에서 가져옵니다.", '选择监控本机还是某台服务器节点。服务器节点列表来自“服务器节点”页的控制通道。', 'Monitor this PC or a server agent. Servers come from the control channel on the Server Agents page.'),
    ('{#0}(오프라인)', '{#0}（离线）', '{#0} (offline)'),
    ("'서버 노드' 페이지에서 Hub 또는 릴레이에 연결한 뒤, 오른쪽 상단의 '모니터링 대상'에서 서버로 전환하면 해당 서버의 CPU, 메모리, 네트워크 상태를 확인할 수 있습니다.", '在“服务器节点”页连接 Hub 或中继后，可以在右上角“监控对象”里切换到服务器，查看它的 CPU、内存和网络。', 'Connect a Hub or relay on the Server Agents page, then pick a server under Source to see its CPU, memory and network.'),
    ('제어 채널에 연결할 수 없습니다: {#0}', '无法连接控制通道：{#0}', 'Cannot reach the control channel: {#0}'),
    ("이 서버의 노드 버전이 오래되어 CPU, 메모리, 네트워크 데이터를 보고하지 않습니다. '서버 노드' 페이지에서 노드 패키지를 다시 생성한 후 서버의 노드 파일을 교체하고 노드를 다시 시작해 주세요.", '这台服务器上的节点版本较旧，不会上报 CPU、内存和网络数据。请在“服务器节点”页重新生成节点包，替换服务器上的节点文件并重启节点。', 'The agent on this server is an older version that does not report CPU, memory or network data. Generate the node again on the Server Agents page, replace the agent files on the server and restart the agent.'),
    ('이 서버에서 시스템 데이터를 읽을 수 없습니다: {#0}', '这台服务器读不到系统数据：{#0}', 'This server cannot read its system data: {#0}'),
    ('서버 노드의 데이터 보고를 기다리는 중…', '正在等待服务器节点上报数据…', 'Waiting for the server agent to report…'),
    ('서버 노드가 오프라인 상태입니다. 아래는 마지막으로 수신한 데이터입니다.', '服务器节点已离线，下面是最后收到的数据。', 'The server agent is offline; showing the last data received.'),
    ('온라인: {#0}. 매초 샘플링되며 약 2초마다 새로고침됩니다.', '在线：{#0}。每秒采样一次，约每 2 秒刷新。', 'Online: {#0}. Sampled every second, refreshed about every 2 seconds.'),
    ('플러그인', '插件', 'Plugins'),
    ('설정', '设置', 'Settings'),
    ('메인 창 표시', '显示主窗口', 'Show Window'),
    ('종료', '退出', 'Quit'),
    ('시스템 트레이로 최소화되었습니다. 종료하려면 트레이 아이콘을 우클릭하세요', '程序已最小化到托盘，右键托盘图标可退出', 'Minimized to tray, right-click tray icon to quit'),
    ('플러그인 페이지 생성 실패: {#0} — {#1}', '插件页面创建失败：{#0} — {#1}', 'Plugin page creation failed: {#0} — {#1}'),
    ('플러그인 페이지 등록 실패: {#0} — {#1}', '插件页面注册失败：{#0} — {#1}', 'Plugin page registration failed: {#0} — {#1}'),
    ('도구', '工具', 'Tools'),
    ('프로토콜', '协议', 'Protocols'),
    ('UI 및 페이지', '界面', 'UI & Pages'),
    ('기타', '其他', 'Misc'),
    ('## 새 플러그인 제출\n\n- **플러그인 ID**: {#0}\n- **이름**: {#1} / {#2}\n- **버전**: {#3}\n- **작성자**: {#4}\n\nFlowBench 클라이언트에서 게시됨.', '## 新插件提交\n\n- **插件 ID**: {#0}\n- **名称**: {#1} / {#2}\n- **版本**: {#3}\n- **作者**: {#4}\n\n由 FlowBench 客户端一键发布。', '## New plugin submission\n\n- **Plugin ID**: {#0}\n- **Name**: {#1} / {#2}\n- **Version**: {#3}\n- **Author**: {#4}\n\nPublished from the FlowBench client.'),
    ('게시 취소', '下架', 'Unpublish'),
    ('즐겨찾기 해제', '取消收藏', 'Remove from favorites'),
    ('즐겨찾기에 추가', '收藏插件', 'Add to favorites'),
    ('즐겨찾기 해제: {#0}', '取消收藏：{#0}', 'Remove from favorites: {#0}'),
    ('즐겨찾기 추가: {#0}', '收藏：{#0}', 'Add to favorites: {#0}'),
    ('플러그인 게시 취소', '下架插件', 'Unpublish Plugin'),
    ("플러그인 '{#0}'의 게시를 취소하시겠습니까?\n\n마켓플레이스 인덱스에서 해당 플러그인을 제거하는 Pull Request가 생성되며, PR이 병합되면 사용자에게 더 이상 표시되지 않습니다. GitHub 승인이 필요합니다.", '确定要下架插件「{#0}」吗？\n\n将创建一个 Pull Request 从市场索引中移除该插件，PR 合并后插件不再对用户可见。需要 GitHub 授权。', 'Unpublish plugin "{#0}"?\n\nThis will create a Pull Request removing it from the marketplace index. It will no longer be visible after the PR is merged. GitHub authorization required.'),
    ('다시 로드', '重载', 'Reload'),
    ('삭제', '删除', 'Remove'),
    ('실행 중', '运行中', 'Running'),
    ('비활성화됨', '已禁用', 'Disabled'),
    ('로드 실패', '加载失败', 'Load failed'),
    ('로드되지 않음', '未加载', 'Not loaded'),
    ('상태: {#0}', '状态：{#0}', 'State: {#0}'),
    ('플러그인 삭제', '删除插件', 'Remove Plugin'),
    ('플러그인 "{#0}"을(를) 삭제하시겠습니까? 플러그인 파일이 디스크에서 제거됩니다.', '确定删除插件"{#0}"？插件文件将从磁盘移除。', 'Remove plugin "{#0}"? Its files will be deleted.'),
    ('플러그인 비활성화: {#0}', '停用插件：{#0}', 'Disable plugin: {#0}'),
    ('플러그인 활성화: {#0}', '启用插件：{#0}', 'Enable plugin: {#0}'),
    ('플러그인 다시 로드: {#0}', '重载插件：{#0}', 'Reload plugin: {#0}'),
    ('플러그인 삭제: {#0}', '删除插件：{#0}', 'Remove plugin: {#0}'),
    ('플러그인은 앱과 동일한 권한을 가진 서드파티 코드이므로 신뢰할 수 있는 출처의 플러그인만 설치해 주세요. 플러그인의 동작에도 면책 조항이 동일하게 적용됩니다.', '插件为第三方代码，拥有与主程序相同的权限，请仅安装可信来源的插件；插件行为同样受免责声明约束。', 'Plugins are third-party code with the same privileges as the app. Only install from trusted sources; the disclaimer applies.'),
    ('플러그인 가져오기…', '导入插件…', 'Import Plugin…'),
    ('플러그인 폴더 열기', '打开插件目录', 'Open Plugin Folder'),
    ('다시 스캔', '重新扫描', 'Rescan'),
    ('플러그인 파일 선택', '选择插件文件', 'Select plugin file'),
    ('Python 플러그인 (*.py);;모든 파일 (*.*)', 'Python 插件 (*.py);;所有文件 (*.*)', 'Python plugin (*.py);;All files (*.*)'),
    ('스캔 완료', '扫描完成', 'Rescan done'),
    ('총 {#0}개의 플러그인이 로드되었습니다', '共加载 {#0} 个插件', '{#0} plugin(s) loaded'),
    ('플러그인 이름, 작성자, 설명으로 검색…', '搜索插件名称、作者、描述…', 'Search by name, author, description…'),
    ('플러그인 검색', '搜索插件', 'Search plugins'),
    ('검색 추천 펼치기', '展开搜索推荐', 'Show search suggestions'),
    ('유형 및 설치 상태로 필터링', '筛选类型和安装状态', 'Filter by type and install status'),
    ('즐겨찾기만 보기', '仅看收藏', 'Favorites only'),
    ('모든 필터 지우기', '清除全部筛选', 'Clear all filters'),
    ('내림차순(클릭하여 전환)', '倒序（点击切换）', 'Descending (click to toggle)'),
    ('플러그인 게시…', '发布插件…', 'Publish a Plugin…'),
    ('새로고침', '刷新', 'Refresh'),
    ('인기 검색어', '热门搜索', 'Popular searches'),
    ('최근 30일 설치 횟수순', '按近 30 天安装次数', 'By installs in the last 30 days'),
    ('설치 통계는 약 2일 지연되므로 현재는 최신 등록순으로 정렬됩니다', '安装统计约有两天延迟，暂按上架时间排列', 'Install stats lag about two days; newest first for now'),
    ('설치 횟수는 매일 업데이트되는 jsDelivr의 공개 다운로드 통계를 기반으로 하며, 새 설치 기록은 약 2일 뒤에 반영됩니다.', '安装次数来自 jsDelivr 的公开下载统计，每天更新一次，新的安装大约两天后才会算进来。', "Install counts come from jsDelivr's public download statistics, which update daily; a new install shows up after about two days."),
    ('설치 1회', '1 次安装', '1 install'),
    ('설치 {#0}회', '{#0} 次安装', '{#0} installs'),
    ('검색 기록', '搜索历史', 'Search history'),
    ('모두 지우기', '全部清空', 'Clear all'),
    ('모든 검색 기록 지우기', '清空全部搜索历史', 'Clear all search history'),
    ('아직 추천 항목이 없습니다. 키워드를 직접 입력하여 검색해 보세요', '暂无推荐，可直接输入关键词搜索', 'No suggestions yet; type a keyword to search'),
    ('마켓플레이스 불러오는 중…', '正在加载市场…', 'Loading marketplace…'),
    (' (오프라인 캐시)', '（离线缓存）', ' (offline cache)'),
    ('검색 추천 접기', '收起搜索推荐', 'Hide search suggestions'),
    ('미설치', '未安装', 'Not installed'),
    ('설치됨', '已安装', 'Installed'),
    ('업데이트 가능', '可更新', 'Updates available'),
    ('전체 상태', '全部状态', 'All states'),
    ('즐겨찾기만 보기 ({#0})', '仅看收藏 ({#0})', 'Favorites only ({#0})'),
    ('마켓플레이스를 불러오지 못했습니다: {#0}\n네트워크를 확인한 후 "새로고침"을 클릭해 주세요.', '市场加载失败：{#0}\n请检查网络后点击"刷新"。', 'Failed to load marketplace: {#0}\nCheck your network and hit Refresh.'),
    ('게시 취소 중…', '下架中…', 'Unpublishing…'),
    ('승인 필요', '需要授权', 'Authorization required'),
    ('브라우저에서 승인해 주세요(코드 {#0}). 승인이 완료되면 게시 취소가 자동으로 계속됩니다.', '请在浏览器中授权（代码 {#0}），授权后将自动继续下架。', 'Authorize in browser (code {#0}), unpublish will continue automatically.'),
    ('총 {#0}개의 플러그인', '共 {#0} 个插件', '{#0} plugin(s) total'),
    ('게시 취소 실패', '下架失败', 'Unpublish failed'),
    ('다운로드 실패', '下载失败', 'Download failed'),
    ('브라우저로 다운로드', '用浏览器下载', 'Open in browser'),
    ('GitHub에 연결할 수 없거나 다운로드 도중 연결이 끊어졌습니다.', '无法连接 GitHub，或者下载中途断开了。', 'Could not reach GitHub, or the download was interrupted.'),
    ('현재 GitHub에서 이 파일을 제공할 수 없습니다.', 'GitHub 暂时无法提供这个文件。', 'GitHub could not provide the file right now.'),
    ('다운로드한 파일이 불완전하거나 손상되어 삭제되었습니다.', '下载的文件不完整或已损坏，已经删除。', 'The downloaded file was incomplete or damaged, so it was deleted.'),
    ('설치 파일을 저장할 수 없습니다. 디스크 여유 공간을 확인해 주세요.', '无法保存安装包，请检查磁盘空间。', 'Could not save the installer. Check that there is enough disk space.'),
    ('다운로드가 완료되지 않았습니다.', '下载没有完成。', 'The download did not finish.'),
    ('"다시 시도"를 눌러 재시도하거나, "브라우저로 다운로드"를 눌러 릴리스 페이지에서 다음 파일을 다운로드하여 실행하세요:\n{#0}', '点“重试”再试一次，或者点“用浏览器下载”，从发布页下载并运行：\n{#0}', 'Click Retry to try again, or Open in browser to download and run this file from the release page:\n{#0}'),
    ('브라우저를 열 수 없습니다. 다음 페이지에 직접 접속해 주세요:\n{#0}', '无法打开浏览器，请手动访问：\n{#0}', 'Could not open a browser. Visit this page yourself:\n{#0}'),
    ('브라우저에서 릴리스 페이지를 열었습니다', '已在浏览器中打开发布页', 'Opened the release page in your browser'),
    ('{#0} 파일을 다운로드하여 실행하면 업데이트가 완료됩니다.', '下载 {#0} 后运行它，就能完成更新。', 'Download {#0} and run it to finish updating.'),
    ('릴리스 페이지 열기', '打开发布页', 'Open release page'),
    ('{#0}: {#1}', '{#0}：{#1}', '{#0}: {#1}'),
    ('플러그인 마켓에 게시', '发布插件到市场', 'Publish to Marketplace'),
    ('게시 절차(무료, 서버 불필요):\n1. 게시할 로컬 플러그인과 아이콘을 선택합니다.\n2. 처음 "원클릭 게시"를 클릭하면 브라우저가 열리며, 한 번만 "승인"하면 됩니다.\n3. 이후에는 클릭 한 번으로 게시할 수 있으며, PR이 병합되면 마켓에 등록됩니다.', '上架流程（免费，无需服务器）：\n1. 选择要发布的本地插件和图标；\n2. 首次点击"一键发布"会打开浏览器，点一次"授权"即可；\n3. 之后每次发布只需一键，PR 合并后即上架。', 'How publishing works (free, no server):\n1. Pick the local plugin and icon;\n2. The first "Publish" click opens your browser for a one-time authorization;\n3. After that every publish is one click. It goes live once the PR is merged.'),
    ('아이콘 없음', '无图标', 'No icon'),
    ('아이콘 선택 (PNG/JPG)…', '选择图标 (PNG/JPG)…', 'Pick Icon (PNG/JPG)…'),
    ('ghp_xxxxxxxxxxxx (public_repo, workflow 권한)', 'ghp_xxxxxxxxxxxx（public_repo, workflow 权限）', 'ghp_xxxxxxxxxxxx (public_repo, workflow)'),
    ('Token 발급', '获取 Token', 'Get Token'),
    ('원클릭 게시', '一键发布', 'Publish (1-Click)'),
    ('JSON 복사', '复制 JSON', 'Copy JSON'),
    ('수동 제출 페이지', '手动提交页面', 'Manual Submission'),
    ('브라우저에 아래 승인 코드를 입력하거나 클릭하여 복사하세요:', '请在浏览器中输入以下授权码，或直接点击复制：', 'Enter this code in your browser, or click to copy:'),
    ('클릭하여 승인 코드 복사', '点击复制授权码', 'Click to copy code'),
    ('브라우저 다시 열기', '重新打开浏览器', 'Reopen Browser'),
    ('아이콘은 base64로 인덱스에 내장되며(최대 64KB), sha256은 무결성 검증에 사용됩니다. Token은 로컬에만 저장되며 PR 생성에만 사용됩니다.', '图标会以 base64 内嵌进索引（上限 64KB）；sha256 用于完整性校验。Token 仅保存在本地，用于创建 PR。', 'Icon is base64-embedded in the index (max 64KB); sha256 for integrity. Token is stored locally and used only to create the PR.'),
    ('닫기', '关闭', 'Close'),
    ('아이콘 선택', '选择图标', 'Pick an icon'),
    ('이미지 (*.png *.jpg *.jpeg)', '图片 (*.png *.jpg *.jpeg)', 'Images (*.png *.jpg *.jpeg)'),
    ('항목 JSON이 클립보드에 복사되었습니다', '条目 JSON 已复制到剪贴板', 'Entry JSON copied to clipboard'),
    ('승인 요청 중…', '正在请求授权…', 'Requesting authorization…'),
    ('GitHub에 연결 중…', '正在连接 GitHub…', 'Connecting to GitHub…'),
    ('브라우저 승인 대기 중…', '等待浏览器授权…', 'Waiting for browser…'),
    ('열린 브라우저에서 "Authorize"를 클릭해 승인을 완료하세요. 브라우저가 자동으로 열리지 않으면 오른쪽의 "브라우저 다시 열기"를 클릭하거나 github.com/login/device에 직접 접속해 코드를 입력하세요.', '请在打开的浏览器中点击「Authorize」完成授权。若浏览器未自动打开，请点击右侧「重新打开浏览器」，或手动访问 github.com/login/device 并输入代码。', "Click Authorize in the opened browser. If it didn't open, click 'Reopen Browser' on the right or visit github.com/login/device and enter the code."),
    ('승인 코드 {#0} 복사됨', '授权码 {#0} 已复制', 'Code {#0} copied'),
    ('게시 중…', '发布中…', 'Publishing…'),
    ('저장소 Fork 중({#0})…', '正在 Fork 仓库（{#0}）…', 'Forking repository ({#0})…'),
    ('플러그인 파일 업로드 중…', '正在上传插件文件…', 'Uploading plugin file…'),
    ('플러그인 인덱스 업데이트 중…', '正在更新插件索引…', 'Updating plugin index…'),
    ('제출 중, 수동 검토 대기 중…', '正在提交，等待人工审核…', 'Submitting, awaiting manual review…'),
    ('게시 실패: {#0}', '发布失败：{#0}', 'Publish failed: {#0}'),
    ('게시 실패', '发布失败', 'Publish failed'),
    ('활성화', '启用', 'Enable'),
    ('활성화됨', '已启用', 'Enabled'),
    ('{#0} 활성화됨', '{#0} 已启用', '{#0} enabled'),
    ('다운로드 중…', '下载中…', 'Downloading…'),
    ('다시 로드 완료', '重载完成', 'Reloaded'),
    ('플러그인을 다시 로드했습니다: {#0}', '插件已重新加载：{#0}', 'Plugin reloaded: {#0}'),
    ('알 수 없는 오류', '未知错误', 'Unknown error'),
    ('다시 로드 실패', '重载失败', 'Reload failed'),
    ('삭제됨', '已删除', 'Removed'),
    ('가져오기 완료', '导入成功', 'Imported'),
    ('플러그인을 가져와 활성화했습니다', '插件已导入并启用', 'Plugin imported and enabled'),
    ('가져오기 실패', '导入失败', 'Import failed'),
    ('시간순', '按时间', 'Time'),
    ('이름순', '按名称', 'Name'),
    ('작성자순', '按作者', 'Author'),
    ('버전순', '按版本', 'Version'),
    ('상태순', '按状态', 'Status'),
    ('이 검색 기록 삭제', '删除这条历史', 'Delete this search'),
    ('인기 검색어 {#0}위: {#1}', '第 {#0} 名热门搜索：{#1}', 'Popular search #{#0}: {#1}'),
    ('검색 기록: {#0}', '搜索历史：{#0}', 'Search history: {#0}'),
    ('검색 기록 삭제: {#0}', '删除搜索历史：{#0}', 'Delete search history: {#0}'),
    ('현재 필터: {#0}', '当前筛选：{#0}', 'Active filters: {#0}'),
    ('전체', '全部', 'All'),
    ('오름차순(클릭하여 전환)', '正序（点击切换）', 'Ascending (click to toggle)'),
    ('설치 가능한 플러그인이 없습니다{#0}{#1}', '暂无可安装的插件{#0}{#1}', 'No installable plugins{#0}{#1}'),
    ('게시 취소 권한 없음', '无权下架', 'Unpublish not allowed'),
    ('플러그인 게시자 본인만 게시를 취소할 수 있습니다.', '只有插件作者可以下架自己的插件。', 'Only the plugin publisher can unpublish this plugin.'),
    ('게시 취소 완료', '下架成功', 'Unpublished'),
    ('{#0} 플러그인이 마켓에서 게시 취소되었습니다. 다른 사용자가 새로고침하면 더 이상 표시되지 않습니다.', '插件 {#0} 已从市场下架，其他用户刷新后不再显示。', 'Plugin {#0} removed from marketplace. It disappears for others after refresh.'),
    ('{#0} 플러그인의 게시 취소 요청이 제출되었습니다. 몇 초 내에 자동으로 반영됩니다.', '插件 {#0} 的下架请求已提交，将在几秒内自动生效。', 'Unpublish request for {#0} submitted. It will take effect within seconds.'),
    ('설치 완료', '安装成功', 'Installed'),
    ('{#0} 설치 및 활성화 완료', '{#0} 已安装并启用', '{#0} installed and enabled'),
    ('설치 실패', '安装失败', 'Install failed'),
    ('로컬 플러그인', '本地插件', 'Local Plugins'),
    ('플러그인 마켓', '插件市场', 'Marketplace'),
    ('로컬 플러그인', '本地插件', 'Local plugins'),
    ('카테고리', '插件分类', 'Category'),
    ('GitHub Token', 'GitHub Token', 'GitHub Token'),
    ('아이콘 크기 초과', '图标过大', 'Icon too large'),
    ('최대 64KB, 현재 {#0}KB', '上限 64KB，当前 {#0}KB', 'Max 64KB, got {#0}KB'),
    ('게시할 수 없음', '无法发布', 'Cannot publish'),
    ('먼저 로컬 플러그인을 선택하세요', '请先选择一个本地插件', 'Please select a local plugin first'),
    ('브라우저가 열리지 않음', '浏览器未打开', "Browser didn't open"),
    ('"브라우저 다시 열기" 버튼을 클릭하거나 코드를 직접 복사하세요', '请点击「重新打开浏览器」按钮或手动复制代码', "Click 'Reopen Browser' or copy the code manually"),
    ('플러그인 파일 없음', '插件文件缺失', 'Plugin file missing'),
    ('플러그인 소스 파일을 찾을 수 없습니다', '找不到插件源文件', 'Cannot find plugin source file'),
    ('저장소 쓰기 권한이 확인되어 바로 게시하는 중…', '检测到仓库写权限，直接上架…', 'Write access detected, publishing directly…'),
    ('✓ 바로 게시됨: {#0}', '✓ 已直接上架：{#0}', '✓ Published directly: {#0}'),
    ('게시 완료', '发布成功', 'Published'),
    ('플러그인이 바로 게시되었습니다. 다른 사용자가 마켓을 새로고침하면 표시됩니다.', '插件已直接上架，其他用户刷新市场即可看到。', 'Plugin is now live. Other users will see it after refreshing the marketplace.'),
    ('✓ 제출됨, 검토 대기 중: {#0}', '✓ 已提交，等待审核：{#0}', '✓ Submitted, awaiting review: {#0}'),
    ('플러그인이 제출되었습니다. PR이 검토 및 병합되면 마켓에 게시됩니다.', '插件已提交，审核通过并合并 PR 后上架。', 'Plugin submitted. It will go live after the PR is reviewed and merged.'),
    ('한국어', '中', 'en'),
    ('설치된 플러그인이 없습니다. "플러그인 가져오기…"를 클릭해 .py 파일을 추가하거나, 플러그인 폴더에 파일을 넣은 뒤 다시 스캔하세요.', '暂无插件。点击"导入插件…"添加 .py 插件文件，或将插件放入插件目录后重新扫描。', 'No plugins yet. Use "Import Plugin…" to add a .py file, or drop plugins into the folder and rescan.'),
    ('{#0}에 일치하는 플러그인이 없습니다. 검색어나 필터를 지워 보세요', '没有找到匹配 {#0} 的插件，可清空关键词或筛选', 'No plugins match {#0}; clear the query or filters'),
    ('먼저 플러그인을 하나 게시하여 승인을 완료하세요. 게시 취소에도 GitHub 계정이 필요합니다.', '请先发布一个插件完成授权，下架也需要 GitHub 身份。', 'Publish a plugin first to complete authorization; unpublish also requires GitHub identity.'),
    ('## 플러그인 게시 취소\n\n- **플러그인 ID**: {#0}\n- **이름**: {#1}\n\nFlowBench 플러그인 마켓의 원클릭 게시 취소 기능으로 자동 생성되었습니다.', '## 下架插件\n\n- **插件 ID**: {#0}\n- **名称**: {#1}\n\n由 FlowBench 插件市场一键下架功能自动创建。', '## Unpublish plugin\n\n- **Plugin ID**: {#0}\n- **Name**: {#1}\n\nCreated automatically by FlowBench Marketplace.'),
    ('로드되지 않음', '未加载', 'not loaded'),
    ('읽기 실패', '读取失败', 'Read failed'),
    ('최초 게시 시 브라우저에서 승인을 확인하거나 GitHub Token을 입력하세요', '首次发布请在浏览器中确认授权，或填写 GitHub Token', 'Confirm authorization in the browser for the first publish, or enter a GitHub Token'),
    ('업데이트', '更新', 'Update'),
    ('설치', '安装', 'Install'),
    ('일치하는 플러그인 {#0} / {#1}개{#2}{#3}', '匹配 {#0} / {#1} 个插件{#2}{#3}', '{#0} / {#1} plugin(s) match{#2}{#3}'),
    ('총 {#0}개 플러그인{#1}{#2}', '共 {#0} 个插件{#1}{#2}', '{#0} plugin(s){#1}{#2}'),
    ('비활성화됨', '已禁用', 'disabled'),
    ('로드 실패', '加载失败', 'load failed'),
    ('다운로드 KB/s', '下行 KB/s', 'Download KB/s'),
    ('업로드 KB/s', '上行 KB/s', 'Upload KB/s'),
    ('차트 일시 중지', '暂停绘图', 'Pause Charts'),
    ('기록 지우기', '清空历史', 'Clear History'),
    ('CSV 내보내기', '导出 CSV', 'Export CSV'),
    ('메모리', '内存', 'Memory'),
    ('TCP 연결 수', 'TCP 连接数', 'TCP Connections'),
    ('프로세스 수', '进程数', 'Processes'),
    ('모니터링 데이터 내보내기', '导出监控数据', 'Export monitoring data'),
    ('CSV 파일 (*.csv)', 'CSV 文件 (*.csv)', 'CSV files (*.csv)'),
    ('시간 범위', '时间窗', 'Window'),
    ('1분', '1 分钟', '1 min'),
    ('5분', '5 分钟', '5 min'),
    ('15분', '15 分钟', '15 min'),
    ('CPU / 메모리 추이', 'CPU / 内存趋势', 'CPU / Memory Trend'),
    ('네트워크 처리량', '网络速率', 'Network Throughput'),
    ('권한 없음', '无权限', 'N/A'),
    ('차트 재개', '继续绘图', 'Resume Charts'),
    ('데이터 없음', '暂无数据', 'No data'),
    ('내보낼 모니터링 기록이 없습니다', '当前没有可导出的监控历史', 'There is no monitoring history to export'),
    ('내보내기 완료', '导出成功', 'Exported'),
    ('모니터링 기록 {#0}건을 내보냈습니다', '已导出 {#0} 条监控记录', 'Exported {#0} monitoring samples'),
    ('내보내기 실패', '导出失败', 'Export failed'),
    ('환경설정 {#0}개 항목을 복원했습니다. 이전 설정은 {#1}에 저장되었습니다.', '已恢复 {#0} 项偏好；原设置已保存为 {#1}。', 'Restored {#0} preferences; previous settings were saved as {#1}.'),
    ('사용자 지정…', '自定义…', 'Custom…'),
    ('테마 색상 선택', '选择主题颜色', 'Choose Theme Color'),
    ('확인', '确定', 'OK'),
    ('색상 편집', '编辑颜色', 'Edit Color'),
    ('빨강', '红', 'Red'),
    ('초록', '绿', 'Green'),
    ('파랑', '蓝', 'Blue'),
    ('백업에는 화면 모양, 언어, 기본 테스트 매개변수, 트레이 및 업데이트 환경설정만 포함됩니다. 승인된 대상, 이전 테스트, 액세스 토큰, 플러그인 비공개 데이터 및 검색 기록은 포함되지 않습니다.', '备份仅包含外观、语言、默认测试参数、托盘和更新偏好；不会包含授权目标、上次测试、访问令牌、插件私有数据或搜索历史。', 'Backups contain only appearance, language, test defaults, tray and update preferences; authorized targets, previous tests, access tokens, private plugin data and search history are excluded.'),
    ('설정 백업 내보내기…', '导出设置备份…', 'Export Settings…'),
    ('설정 백업 복원…', '恢复设置备份…', 'Restore Settings…'),
    ('환경설정 초기화', '恢复偏好默认', 'Reset Preferences'),
    ('진단 요약 복사', '复制诊断摘要', 'Copy Diagnostics'),
    ('로그 내보내기', '导出日志', 'Export Log'),
    ('로그 폴더 열기', '打开日志目录', 'Open Log Folder'),
    ('면책 조항 보기', '查看免责声明', 'View Disclaimer'),
    ('업데이트 확인', '检查更新', 'Check for Updates'),
    ('공식 웹사이트: {#0}', '官方网站：{#0}', 'Official Website: {#0}'),
    ('공식 문서: {#0}', '官方文档：{#0}', 'Official Docs: {#0}'),
    ('GitHub 홈페이지: {#0}', 'GitHub 主页：{#0}', 'GitHub: {#0}'),
    ('확인 중…', '检查中…', 'Checking…'),
    ('저장 실패', '保存失败', 'Save Failed'),
    ('설정을 저장할 수 없습니다({#0}): {#1}', '无法保存设置：{#0}：{#1}', 'Could not save setting {#0}: {#1}'),
    ('저장됨', '已保存', 'Saved'),
    ('인터페이스 언어는 다시 시작한 후 완전히 적용됩니다', '界面语言将在重启后完全生效', 'Language fully applies after restart'),
    ('다시 시작 필요', '需要重启', 'Restart Required'),
    ('언어 설정을 복원했습니다. 인터페이스 언어는 다시 시작한 후 완전히 적용됩니다.', '已恢复语言偏好，界面语言将在重启后完全生效。', 'The language preference was restored and will fully apply after restart.'),
    ('설정 백업 내보내기', '导出设置备份', 'Export settings backup'),
    ('JSON 설정 백업 (*.json)', 'JSON 设置备份 (*.json)', 'JSON settings backup (*.json)'),
    ('백업 내보내기 완료', '备份已导出', 'Backup Exported'),
    ('안전한 환경설정 {#0}개 항목을 저장했습니다. 민감한 데이터는 제외되었습니다.', '已写入 {#0} 项安全偏好，敏感数据未包含。', 'Saved {#0} safe preferences; sensitive data was excluded.'),
    ('설정 백업 복원', '恢复设置备份', 'Restore settings backup'),
    ('JSON 설정 백업 (*.json);;모든 파일 (*.*)', 'JSON 设置备份 (*.json);;所有文件 (*.*)', 'JSON settings backup (*.json);;All files (*.*)'),
    ('설정 백업 복원', '恢复设置备份', 'Restore Settings Backup'),
    ('백업의 안전한 환경설정으로 현재 설정을 덮어씁니다. 복원 전에 settings.json.bak 파일이 자동으로 생성되며, 승인된 대상, 액세스 토큰, 플러그인 비공개 데이터 및 테스트 기록은 변경되지 않습니다. 계속하시겠습니까?', '将使用备份中的安全偏好覆盖当前偏好。恢复前会自动创建 settings.json.bak；授权目标、访问令牌、插件私有数据和测试历史不会改变。是否继续？', 'Safe preferences in the backup will replace the current preferences. A settings.json.bak file will be created first; authorized targets, access tokens, private plugin data and test history will not change. Continue?'),
    (' 허용 목록에 없는 필드 {#0}개를 안전하게 무시했습니다.', ' 已安全忽略 {#0} 个非白名单字段。', ' Safely ignored {#0} non-allowlisted fields.'),
    ('설정 복원 완료', '设置已恢复', 'Settings Restored'),
    ('화면 모양, 언어, 기본 테스트 매개변수, 트레이 및 업데이트 환경설정이 초기화됩니다. 동의 상태, 승인된 대상, 액세스 토큰, 플러그인 및 비공개 데이터는 삭제되지 않습니다. 계속하시겠습니까?', '将重置外观、语言、默认测试参数、托盘和更新偏好。授权状态、授权目标、访问令牌、插件及其私有数据不会被清除。是否继续？', 'This resets appearance, language, test defaults, tray and update preferences. Consent, authorized targets, access tokens, plugins and private plugin data will not be cleared. Continue?'),
    ('환경설정 초기화 완료', '偏好已重置', 'Preferences Reset'),
    ('기본 환경설정 {#0}개 항목을 복원했으며, 민감한 데이터는 그대로 유지되었습니다.', '已恢复 {#0} 项默认偏好，敏感状态保持不变。', 'Restored {#0} default preferences; sensitive state was preserved.'),
    ('다크', '深色', 'Dark'),
    ('라이트', '浅色', 'Light'),
    ('패키지 버전', '打包版本', 'Packaged'),
    ('소스 실행', '源码运行', 'Source'),
    ('개인정보 보호: 토큰, 승인된 대상, 테스트 대상, 플러그인 비공개 데이터, 검색 기록 및 로컬 절대 경로는 제외되었습니다.', '隐私：已排除令牌、授权目标、测试目标、插件私有数据、搜索历史和本机绝对路径。', 'Privacy: tokens, authorized/test targets, private plugin data, search history and absolute local paths are excluded.'),
    ('민감 정보가 제거된 진단 요약이 클립보드에 복사되었습니다.', '脱敏诊断摘要已复制到剪贴板。', 'The redacted diagnostic summary was copied to the clipboard.'),
    ('로그 내보내기', '导出日志', 'Export log'),
    ('로그 파일 (*.log *.txt)', '日志文件 (*.log *.txt)', 'Log files (*.log *.txt)'),
    ('{#0}건의 기록', '{#0} 条记录', '{#0} entries'),
    ('테마 색상을 저장할 수 없습니다: {#0}', '无法保存主题颜色：{#0}', 'Could not save the theme color: {#0}'),
    ('화면 모양', '外观', 'Appearance'),
    ('다크 모드', '深色模式', 'Dark mode'),
    ('Fluent 다크 테마', 'Fluent 深色主题', 'Fluent dark theme'),
    ('테마 색상', '主题颜色', 'Theme color'),
    ('버튼, 진행 표시 등의 강조 색상으로, 선택 즉시 적용됩니다', '按钮、进度环等强调色，选择后立即生效', 'Accent color for buttons and highlights; applies instantly'),
    ('페이지 애니메이션', '页面动画', 'Page animations'),
    ('페이지 전환 및 컨트롤 순차 표시 효과를 활성화합니다', '启用页面切换和控件依次浮现效果', 'Enable page transitions and staggered control reveals'),
    ('닫을 때 트레이로 최소화', '关闭时最小化到托盘', 'Minimize to tray on close'),
    ('창을 닫을 때 앱을 시스템 트레이에서 계속 실행합니다', '关闭窗口时程序将驻留系统托盘', 'Keep app running in system tray when closing window'),
    ('시스템 시작 시 자동 실행', '开机自启动', 'Launch at startup'),
    ('시스템 로그인 시 FlowBench를 자동으로 실행합니다(트레이 최소화 사용 시 트레이로 조용히 시작)', '登录系统时自动启动 FlowBench（开启托盘驻留时将静默启动到托盘）', 'Automatically launch FlowBench on system sign-in (starts silently in tray when minimize-to-tray is enabled)'),
    ('시스템 시작 시 자동 실행이 활성화되었습니다', '已开启开机自启动', 'Launch at startup enabled'),
    ('시스템 시작 시 자동 실행이 비활성화되었습니다', '已关闭开机自启动', 'Launch at startup disabled'),
    ('시스템 시작 시 자동 실행 설정을 업데이트할 수 없습니다: {#0}', '无法更新开机自启动设置：{#0}', 'Could not update startup setting: {#0}'),
    ('시작 시 자동으로 업데이트 확인', '启动时自动检查更新', 'Auto-check for updates on launch'),
    ('새 버전이 있을 때 알림 표시', '发现新版本时弹窗提示', 'Show notification when new version is available'),
    ('중국 본토 미러', '中国大陆镜像', 'Mainland China mirror'),
    ('업데이트 확인 및 플러그인 다운로드 시 Gitee 미러(https://gitee.com/flowbench-org/flowbench)를 우선 사용합니다', '优先使用 Gitee 镜像（https://gitee.com/flowbench-org/flowbench）检查更新与下载插件', 'Prefer the Gitee mirror (https://gitee.com/flowbench-org/flowbench) for update checks and marketplace plugins'),
    ('중국 본토 미러(Gitee)가 활성화되었습니다', '已开启中国大陆镜像（Gitee）', 'Mainland China mirror (Gitee) enabled'),
    ('중국 본토 미러가 비활성화되어 GitHub로 전환되었습니다', '已关闭中国大陆镜像，已切回 GitHub', 'Mainland China mirror disabled; switched back to GitHub'),
    ('Gitee 미러: {#0}', 'Gitee 镜像：{#0}', 'Gitee Mirror: {#0}'),
    ('Gitee 미러에 아직 릴리스가 게시되지 않았습니다. 릴리스 페이지를 확인하거나 중국 본토 미러를 비활성화해 주세요.', 'Gitee 镜像暂未发布发行版，请前往发布页查看或关闭中国大陆镜像。', 'No release has been published on the Gitee mirror yet. Open the release page or disable the Mainland China mirror.'),
    ('중국 본토 미러에서는 설치 통계를 지원하지 않아 최신 게시순으로 정렬됩니다', '中国大陆镜像暂不支持安装统计，按上架时间排列', 'Install stats are unavailable on the Mainland China mirror; newest first'),
    ('Gitee 미러는 파일별 다운로드 통계를 제공하지 않으므로 인기 검색어가 플러그인 게시일순으로 정렬됩니다.', 'Gitee 镜像不提供单文件下载统计，热门搜索将按插件上架时间排列。', 'The Gitee mirror does not provide per-file download statistics; popular searches are sorted by release date.'),
    ('Gitee 미러에서 일시적으로 요청 횟수를 제한하고 있습니다. 잠시 후 다시 시도하거나 릴리스 페이지에서 확인해 주세요.', 'Gitee 镜像暂时限制了查询次数，请过一会儿再试，或者打开发布页查看。', 'Gitee mirror is limiting requests for now. Try again later, or open the release page.'),
    ('Gitee 미러에 연결할 수 없습니다. 네트워크 설정을 확인해 주세요.', '连不上 Gitee 镜像，请检查网络设置。', 'Could not reach the Gitee mirror. Check your network settings.'),
    ('Gitee 미러에서 예기치 않은 응답을 반환했습니다. 잠시 후 다시 시도해 주세요.', 'Gitee 镜像返回了意外的结果，请稍后再试。', 'Gitee mirror sent an unexpected reply. Try again later.'),
    ('현재 버전(v{#0})이 Gitee 미러의 최신 버전과 일치합니다.', '当前版本 v{#0}，与 Gitee 镜像最新版本一致。', 'You are on the latest version (v{#0}) on the Gitee mirror.'),
    ('"업데이트"를 클릭하면 브라우저에서 Gitee 릴리스 페이지가 열려 설치 파일을 다운로드할 수 있습니다.', '点“去更新”将在浏览器中打开 Gitee 发布页下载安装包。', 'Click Update to open the Gitee Releases page in your browser.'),
    ('Gitee 미러에 연결 중…', '正在连接 Gitee 镜像…', 'Connecting to Gitee mirror…'),
    ('Gitee 미러에 연결할 수 없거나 다운로드 도중 연결이 끊어졌습니다.', '无法连接 Gitee 镜像，或者下载中途断开了。', 'Could not reach the Gitee mirror, or the download was interrupted.'),
    ('Gitee 미러에서 현재 이 파일을 제공할 수 없습니다.', 'Gitee 镜像暂时无法提供这个文件。', 'Gitee mirror could not provide the file right now.'),
    ('시스템 설정 따름', '跟随系统', 'Auto (system)'),
    ('중국어(간체)', '简体中文', 'Simplified Chinese'),
    ('인터페이스 언어', '界面语言', 'Language'),
    ('시스템 언어에 따라 자동 선택(기본값)', '跟随系统语言自动选择（默认）', 'Auto-follow system language (default)'),
    ('기본 매개변수', '默认参数', 'Defaults'),
    ('기본 동시 스레드', '默认并发线程', 'Default concurrency'),
    ('새 세션의 초기 스레드 수', '新会话的初始线程数', 'Initial thread count'),
    ('타임아웃(ms)', '超时(ms)', 'Timeout (ms)'),
    ('요청당 타임아웃 시간', '单请求超时时间', 'Per-request timeout'),
    ('기본 요청 속도 상한(QPS)', '默认速率上限(QPS)', 'Default rate cap'),
    ('토큰 버킷 채우기 속도', '令牌桶填充速率', 'Token bucket fill rate'),
    ('기본 지속 시간(초)', '默认持续时间(秒)', 'Default duration (s)'),
    ('새 세션의 초기 테스트 지속 시간', '新会话的初始测试时长', 'Initial test duration for new sessions'),
    ('기본 패킷 크기(바이트)', '默认报文大小(字节)', 'Default packet size (bytes)'),
    ('TCP, UDP 및 플러그인 프로토콜의 전송 페이로드 크기', 'TCP、UDP 与插件协议的发送载荷大小', 'Payload size for TCP, UDP and plugin protocols'),
    ('부하 테스트 엔진', '压测引擎', 'Load engine'),
    ('자동(권장)', '自动（推荐）', 'Auto (recommended)'),
    ('네이티브 엔진(Rust)', '原生引擎（Rust）', 'Native engine (Rust)'),
    ('Python 엔진', 'Python 引擎', 'Python engine'),
    ('엔진 선택', '引擎选择', 'Engine'),
    ('자동: 네이티브 엔진이 감지되면 사용하고, 없으면 Python 엔진을 사용합니다. HTTP/HTTPS에만 적용되며 TCP, UDP, ICMP 및 플러그인 프로토콜은 항상 Python 엔진을 사용합니다.', '自动：找到原生引擎就用它，否则用 Python 引擎。只影响 HTTP/HTTPS；TCP、UDP、ICMP 和插件协议始终使用 Python 引擎。', 'Auto uses the native engine when it is found, else the Python engine. Only HTTP/HTTPS; TCP, UDP, ICMP and plugin protocols always use the Python engine.'),
    ('네이티브 엔진 감지됨: ', '已找到原生引擎：', 'Native engine found: '),
    ("네이티브 엔진을 찾을 수 없음: '네이티브 엔진(Rust)'이 선택되어 있으면 HTTP/HTTPS 부하 테스트를 시작할 수 없습니다. '자동(권장)'을 선택해 주세요.", '未找到原生引擎：选择“原生引擎（Rust）”时 HTTP/HTTPS 压测无法启动，请改用“自动（推荐）”。', 'Native engine not found: while “Native engine (Rust)” is selected, HTTP/HTTPS tests cannot start. Choose “Auto (recommended)” instead.'),
    ('네이티브 엔진을 찾을 수 없어 HTTP/HTTPS 부하 테스트에 Python 엔진을 사용합니다.', '未找到原生引擎，HTTP/HTTPS 压测将使用 Python 引擎。', 'Native engine not found; HTTP/HTTPS tests use the Python engine.'),
    ('백업 및 진단', '备份与诊断', 'Backup & Diagnostics'),
    ('감사 로그', '审计日志', 'Audit Log'),
    ('정보', '关于', 'About'),
    ('적법하게 승인된 성능 테스트 용도로만 사용하세요.', '仅用于合法授权的性能测试。', 'For legally authorized testing only.'),
    ('공식 웹사이트', '官网', 'Website'),
    ('문서', '文档', 'Documentation'),
    ('작성자', '作者', 'Author'),
    ('테마 설정을 저장할 수 없습니다: {#0}', '无法保存主题设置：{#0}', 'Could not save the theme setting: {#0}'),
    ('애니메이션 설정을 저장할 수 없습니다: {#0}', '无法保存动画设置：{#0}', 'Could not save the animation setting: {#0}'),
    ('언어 설정을 저장할 수 없습니다: {#0}', '无法保存语言设置：{#0}', 'Could not save the language setting: {#0}'),
    ('알 수 없음', '未知', 'Unknown'),
    ('예', '是', 'Yes'),
    ('아니요', '否', 'No'),
    ('민감 정보 제거 진단 요약', '脱敏诊断摘要', 'Redacted Diagnostic Summary'),
    ('생성 시각: ', '生成时间：', 'Generated: '),
    ('앱 버전: ', '应用版本：', 'App version: '),
    ('운영체제: ', '操作系统：', 'OS: '),
    ('Python: ', 'Python：', 'Python: '),
    ('PySide6 / Qt: ', 'PySide6 / Qt：', 'PySide6 / Qt: '),
    ('Fluent Widgets: ', 'Fluent Widgets：', 'Fluent Widgets: '),
    ('테마 / 강조색: ', '主题 / 强调色：', 'Theme / accent: '),
    ('작업 표시줄 및 트레이 아이콘 테마 연동', '任务栏与托盘图标跟随主题', 'Adaptive taskbar & tray icons'),
    ('활성화하면 다크 모드에서 작업 표시줄 및 시스템 트레이 아이콘도 다크 스타일로 전환됩니다. 비활성화하면 항상 라이트 아이콘을 유지합니다', '开启后，深色模式下任务栏和系统托盘图标也会切换为深色样式；关闭则始终保持浅色图标', 'Switch taskbar and system tray icons to the dark variant in dark mode; keep the light icon when off'),
    ('아이콘 테마 연동: ', '图标跟随深浅色：', 'Adaptive icons: '),
    ('언어: ', '语言：', 'Language: '),
    ('페이지 애니메이션: ', '页面动画：', 'Page animations: '),
    ('기본 스레드 / 타임아웃 / QPS: ', '默认线程 / 超时 / QPS：', 'Defaults threads / timeout / QPS: '),
    ('기본 지속 시간 / 패킷 크기: ', '默认时长 / 数据包：', 'Default duration / packet: '),
    ('트레이로 최소화 / 자동 업데이트: ', '最小化到托盘 / 自动更新：', 'Tray minimize / auto update: '),
    ('부하 테스트 엔진: ', '压测引擎：', 'Load engine: '),
    ('중국 본토 미러: ', '中国大陆镜像：', 'Mainland China mirror: '),
    ('열기 실패', '打开失败', 'Open Failed'),
    ('동시 스레드', '并发线程', 'Threads'),
    ('요청 속도 상한', '速率上限', 'Rate limit'),
    ('패킷 크기', '报文大小', 'Packet size'),
    ('타임아웃', '超时', 'Timeout'),
    ('설정 디렉터리 쓰기 가능: ', '设置目录可写：', 'Settings directory writable: '),
    ('감사 로그: ', '审计日志：', 'Audit log: '),
    ('충돌 로그: ', '崩溃日志：', 'Crash log: '),
    ('플러그인(전체/실행 중/비활성화/오류/미로드): ', '插件（总数/运行/禁用/错误/未加载）：', 'Plugins (total/running/disabled/error/unloaded): '),
    ('내보내기 실패', '导出失败', 'Export Failed'),
    ('설정 백업을 저장할 수 없습니다: {#0}', '无法写入设置备份：{#0}', 'Could not write the settings backup: {#0}'),
    ('복원 실패', '恢复失败', 'Restore Failed'),
    ('백업 파일이 유효하지 않거나, 버전이 호환되지 않거나, 쓸 수 없습니다: {#0}', '备份无效、版本不兼容或无法写入：{#0}', 'The backup is invalid, incompatible, or could not be written: {#0}'),
    ('초기화 실패', '重置失败', 'Reset Failed'),
    ('기본 환경설정을 저장할 수 없습니다: {#0}', '无法保存默认偏好：{#0}', 'Could not save default preferences: {#0}'),
    ('시스템 설정 따름', '跟随系统', 'System'),
    ('사용 가능({#0}바이트)', '可用（{#0} 字节）', 'Available ({#0} bytes)'),
    ('없음', '不存在', 'Not found'),
    ('복사 실패', '复制失败', 'Copy Failed'),
    ('진단 요약을 생성할 수 없습니다: {#0}', '无法生成诊断摘要：{#0}', 'Could not create the diagnostic summary: {#0}'),
    ('네트워크 부하 테스트 및 성능 모니터링', '网络压力测试与性能监控', 'Network Stress Testing & Performance Monitoring'),
    ('연결 거부됨', '连接被拒', 'Connection refused'),
    ('연결 재설정됨', '连接被重置', 'Connection reset'),
    ('네트워크 연결 불가', '网络不可达', 'Unreachable'),
    ('DNS 해석 실패', 'DNS 解析失败', 'DNS resolution failed'),
    ('TLS 핸드셰이크 실패', 'TLS 握手失败', 'TLS handshake failed'),
    ('인증서 오류', '证书错误', 'Certificate error'),
    ('연결 종료됨', '连接已关闭', 'Connection closed'),
    ('연결 오류', '连接错误', 'Connection error'),
    ('ICMP 응답 없음', 'ICMP 无响应', 'ICMP no reply'),
    ('시스템 오류 {#0}', '系统错误 {#0}', 'OS error {#0}'),
    ('요약 복사', '复制摘要', 'Copy Summary'),
    ('보고서 내보내기', '导出报告', 'Export Report'),
    ('아직 실행된 테스트가 없습니다.', '尚未执行测试。', 'No test executed yet.'),
    ('설정 내보내기', '导出配置', 'Export Config'),
    ('JSON 설정 (*.json)', 'JSON 配置 (*.json)', 'JSON Config (*.json)'),
    ('설정 가져오기', '导入配置', 'Import Config'),
    ('JSON 설정 (*.json);;모든 파일 (*.*)', 'JSON 配置 (*.json);;所有文件 (*.*)', 'JSON Config (*.json);;All Files (*.*)'),
    ('https://example.com\n127.0.0.1\napi.example.com', 'https://example.com\n127.0.0.1\napi.example.com', 'https://example.com\n127.0.0.1\napi.example.com'),
    ('플러그인 대상', '插件目标', 'Plugin Targets'),
    ('준비됨', '就绪', 'Ready'),
    ('최근 실패 원인: —', '最近失败原因：—', 'Last error: —'),
    ('테스트 시작', '开始测试', 'Start'),
    ('테스트 중지', '停止测试', 'Stop'),
    ('참고: 모든 대상은 먼저 승인을 확인해야 하며, 요청 속도와 동시성은 토큰 버킷 제한으로 보호됩니다.', '提示：所有目标须先通过授权确认；速率与并发受令牌桶限速保护。', 'Note: every target requires authorization; rate is capped by token bucket.'),
    ('설정 미리보기 · 테스트가 자동으로 시작되지 않으며, 실제 성능은 실행 통계를 기준으로 합니다.', '配置预览 · 不会自动开始测试，实际性能以运行统计为准。', 'Configuration preview only; measured performance appears above.'),
    ('총 {#0}초', '共 {#0} 秒', '{#0} seconds in total'),
    ('대상당 스레드 {#0}개 × 대상 {#1}개', '每目标 {#0} 个线程 × {#1} 个目标', '{#0} threads per target × {#1} targets'),
    ('대상당 상한 {#0} QPS × 대상 {#1}개이며, 실측 속도가 아닙니다.', '每目标上限 {#0} QPS × {#1} 个目标；并非实测速率。', '{#0} QPS cap per target × {#1} targets; not a measured rate.'),
    ('해석할 수 없는 대상 주소가 {#0}개 있습니다. 먼저 수정해 주세요.', '有 {#0} 个地址无法解析，请先修正。', '{#0} invalid target address(es); correct them first.'),
    ('승인 기록 지우기', '清空授权记录', 'Clear Authorizations'),
    ('이 기기에 저장된 모든 대상 승인 기록이 삭제됩니다. 다음에 해당 대상을 테스트할 때 다시 확인해야 합니다. 계속하시겠습니까?', '将删除本机保存的全部目标授权。下次测试这些目标时需要重新确认，是否继续？', 'All saved target authorizations will be removed. You will need to confirm them again before the next test. Continue?'),
    ('모든 대상 승인 기록을 지웠습니다', '已清空全部目标授权记录', 'All target authorizations cleared'),
    ('지우기 완료', '已清空', 'Cleared'),
    ('대상 승인 기록이 삭제되었습니다', '目标授权记录已删除', 'Target authorizations removed'),
    ('부하 테스트 시작(대상 {#0}개): {#1} threads={#2} rate={#3} duration={#4}s', '开始压测({#0}目标): {#1} threads={#2} rate={#3} duration={#4}s', 'Starting stress test ({#0} target(s)): {#1} threads={#2} rate={#3} duration={#4}s'),
    ('테스트 진행 중...', '测试进行中...', 'Test in progress...'),
    ('시작 중...', '启动中...', 'Starting...'),
    ('부하 테스트를 수동으로 중지했습니다', '手动停止压测', 'Stress test stopped manually'),
    ('완료됨', '已完成', 'Completed'),
    ('대상 {#0}개  |  지속 시간 {#1}\n', '共 {#0} 个目标  |  持续 {#1}\n', '{#0} targets  |  Duration {#1}\n'),
    ('합계 {#0}  성공 {#1}  실패 {#2}(오류율 {#3}%)\n', '合计 {#0}  成功 {#1}  失败 {#2}（错误率 {#3}%）\n', 'Total {#0}  success {#1}  failed {#2} (error rate {#3}%)\n'),
    ('평균 지연 {#0} ms   P50 {#1} ms   P90 {#2} ms   P99 {#3} ms\n', '平均延迟 {#0} ms   P50 {#1} ms   P90 {#2} ms   P99 {#3} ms\n', 'Avg latency {#0} ms   P50 {#1} ms   P90 {#2} ms   P99 {#3} ms\n'),
    ('총 전송량 {#0}   요청 속도 상한 {#1} QPS', '总发送流量 {#0}   速率上限 {#1} QPS', 'Total sent {#0}   Rate cap {#1} QPS'),
    (', ', '，', ', '),
    ('×', '×', 'x'),
    ('부하 테스트 완료: total={#0} success={#1} fail={#2} errors={#3}', '压测完成: total={#0} success={#1} fail={#2} errors={#3}', 'Stress test finished: total={#0} success={#1} fail={#2} errors={#3}'),
    ('대상 가져오기 완료', '已导入目标', 'Targets imported'),
    ('플러그인 제공: 총 {#0}개', '来自插件：共 {#0} 个', 'From plugin: {#0} item(s)'),
    ('보고서 요약이 클립보드에 복사되었습니다', '报告摘要已复制到剪贴板', 'Report summary copied to clipboard'),
    ('내보내기 형식 선택', '选择导出格式', 'Choose format'),
    ('보고서 내보내기', '导出报告', 'Export report'),
    ('모든 파일 (*.*)', '所有文件 (*.*)', 'All files (*.*)'),
    ('요약 보고서', '汇总报告', 'Summary Report'),
    ('내보낼 수 없음', '无法导出', 'Cannot Export'),
    ('내보내기 전에 대상 주소를 하나 이상 입력해 주세요', '请至少填写一个目标地址', 'Enter at least one target before exporting'),
    ('{#0}에 저장되었습니다', '已保存到 {#0}', 'Saved to {#0}'),
    ('설정 내보내기 완료: {#0}', '配置已导出: {#0}', 'Config exported: {#0}'),
    ('가져올 수 없음', '无法导入', 'Cannot Import'),
    ('테스트가 실행 중입니다. 먼저 중지해 주세요', '测试正在运行中，请先停止', 'Test is running; stop it first'),
    ('가져오기 실패', '导入失败', 'Import Failed'),
    ('설정 파일 형식이 올바르지 않습니다', '配置文件格式无效', 'Config file has invalid format'),
    ('버전 안내', '版本提示', 'Version Notice'),
    ('이 설정 파일은 더 최신 버전의 FlowBench(v{#0})에서 생성되어 일부 설정이 인식되지 않을 수 있습니다.', '配置文件来自更新版本的 FlowBench（v{#0}），部分设置可能无法识别。', 'Config is from a newer FlowBench (v{#0}); some settings may be ignored.'),
    ('대상 설정 {#0}개를 불러왔습니다', '已加载 {#0} 个目标配置', 'Loaded {#0} target(s)'),
    ('설정 가져오기 완료: {#0}', '配置已导入: {#0}', 'Config imported: {#0}'),
    ('대상 설정', '目标配置', 'Target Configuration'),
    ('대상 주소(한 줄에 하나씩 입력, 다중 대상 동시 테스트 지원)', '目标地址（每行一个，支持多目标同时测试）', 'Targets (one per line; multiple targets run in parallel)'),
    ('동시 스레드 수(대상별)', '并发线程数（每目标）', 'Concurrency Threads (per target)'),
    ('지속 시간', '持续时间', 'Duration'),
    ('초', '秒', 'sec'),
    ('분', '分钟', 'min'),
    ('시간', '小时', 'hour'),
    ('일', '天', 'day'),
    ('요청 헤더(HTTP, 선택 사항)', '请求头(HTTP, 可选)', 'Headers (HTTP, optional)'),
    ('승인된 대상', '已授权目标', 'Authorized Targets'),
    ('실행 상태', '运行状态', 'Status'),
    ('성공', '成功', 'Success'),
    ('평균 지연(ms)', '平均延迟(ms)', 'Avg Latency (ms)'),
    ('활성 스레드', '活跃线程', 'Active Threads'),
    ('테스트 계획', '测试计划', 'Test plan'),
    ('대상 수', '目标数量', 'Target count'),
    ('총 동시성 상한', '总并发上限', 'Total concurrency'),
    ('총 요청 속도 상한', '总速率上限', 'Total rate limit'),
    ('대상을 추가하면 승인 진행 상태가 표시됩니다.', '添加目标后显示授权进度。', 'Add targets to see authorization progress.'),
    ('(없음)', '（暂无）', '(none)'),
    ('지우기 실패', '清空失败', 'Clear Failed'),
    ('승인 기록을 저장할 수 없습니다: {#0}', '授权记录无法保存：{#0}', 'Could not save authorization changes: {#0}'),
    ('대상 주소를 하나 이상 입력해 주세요', '请至少输入一个目标地址', 'Enter at least one target'),
    ('대상당 요청 속도 상한이 {#0} QPS이며 총 {#1}개 대상입니다(합계 약 {#2} QPS). 모든 대상에 대한 승인을 보유하고 있으며 대상이 이 속도를 감당할 수 있는지 다시 한번 확인해 주세요.', '每个目标速率上限 {#0} QPS，共 {#1} 个目标（合计约 {#2} QPS）。请再次确认您拥有全部目标授权，且目标可承受该速率。', 'Rate cap is {#0} QPS per target, {#1} target(s) total (~{#2} QPS combined). Confirm again that all targets are authorized and can handle this rate.'),
    ('부하 테스트를 시작할 수 없습니다. 설정을 확인해 주세요', '无法启动压测，请检查配置', 'Cannot start stress test, check configuration'),
    ('시작 전에 부하 테스트가 취소되었습니다', '压测在启动前已取消', 'Stress test cancelled before startup'),
    ('실행 중 · 대상 {#0}개', '运行中 · {#0} 个目标', 'Running · {#0} targets'),
    ('최근 실패 원인: {#0}', '最近失败原因：{#0}', 'Last error: {#0}'),
    ('초', '秒', 's'),
    ('• {#0}://{#1}  총 {#2} 성공 {#3} 실패 {#4}({#5}%) 평균 {#6} ms  {#7}\n', '• {#0}://{#1}  共 {#2} 成功 {#3} 失败 {#4}（{#5}%）平均 {#6} ms  {#7}\n', '• {#0}://{#1}  total {#2} ok {#3} fail {#4} ({#5}%) avg {#6} ms  {#7}\n'),
    ('대상 {#0}://{#1}  |  지속 시간 {#2}\n', '目标 {#0}://{#1}  |  持续 {#2}\n', 'Target {#0}://{#1}  |  Duration {#2}\n'),
    ('총 요청 {#0}  성공 {#1}  실패 {#2}(오류율 {#3}%)\n', '总请求 {#0}  成功 {#1}  失败 {#2}（错误率 {#3}%）\n', 'Total {#0}  Success {#1}  Failed {#2} (error rate {#3}%)\n'),
    ('실패 원인 분포: {#0}', '失败原因分布：{#0}', 'Failure reasons: {#0}'),
    ('대상 없음', '无目标', 'No targets'),
    ('해당 플러그인이 대상을 반환하지 않았습니다', '该插件未返回任何目标', 'The plugin returned no targets'),
    ('보고서 없음', '暂无报告', 'No report'),
    ('먼저 부하 테스트를 한 번 실행해 주세요', '请先执行一次压测', 'Run a stress test first'),
    ('현재 보고서에 복사할 내용이 없습니다', '当前报告没有可复制的内容', 'The current report has no content to copy'),
    ('보고서 내보내기 완료: {#0}', '报告已导出: {#0}', 'Report exported: {#0}'),
    ('보고서 내보내기 완료(CSV): {#0}', '报告已导出(CSV): {#0}', 'Report exported (CSV): {#0}'),
    ('{#0} → {#1}', '{#0} → {#1}', '{#0} → {#1}'),
    ('보고서 내보내기 완료({#0}): {#1}', '报告已导出({#0}): {#1}', 'Report exported ({#0}): {#1}'),
    ('유효하지 않은 설정', '配置无效', 'Invalid Config'),
    ('설정 파일에 대상 주소가 누락되었습니다', '配置文件缺少目标地址', 'Config file is missing targets'),
    ('설정 파일 형식 오류: {#0}', '配置文件格式错误：{#0}', 'Bad config format: {#0}'),
    ('파일에 쓸 수 없습니다: {#0}', '无法写入文件：{#0}', 'Cannot write file: {#0}'),
    ('파일을 읽을 수 없습니다: {#0}', '无法读取文件：{#0}', 'Cannot read file: {#0}'),
    ('설정 파일의 버전 필드가 올바르지 않습니다', '配置文件版本字段无效', 'Config file has an invalid version field'),
    ('포트', '端口', 'Port'),
    ('프로토콜', '协议', 'Protocol'),
    ('요청 속도 상한(QPS)', '速率上限(QPS)', 'Rate Limit (QPS)'),
    ('승인됨 {#0} / {#1} · 확인이 필요한 대상이 있습니다', '已授权 {#0} / {#1} · 尚有目标需要确认', 'Authorized {#0} / {#1} · Confirmation required'),
    ('승인됨 {#0} / {#1} · 모든 대상이 승인되었습니다', '已授权 {#0} / {#1} · 所有目标已授权', 'Authorized {#0} / {#1} · All targets authorized'),
    ('유효하지 않은 대상: {#0}', '无效目标：{#0}', 'Invalid target: {#0}'),
    ('고속 요청이 확인되지 않아 테스트가 취소되었습니다', '高速率未确认，测试已取消', 'High rate not confirmed; cancelled'),
    ('플러그인 대상 가져오기 실패', '插件目标获取失败', 'Plugin target fetch failed'),
    ('상한 미보고(구버전 노드)', '未报告上限（旧版节点）', 'Limits not reported (older agent)'),
    ('노드 상한', '节点上限', 'Agent limits'),
    ('스레드', '线程', 'threads'),
    ('노드는 이 상한을 초과하는 작업을 거부합니다. 나중에 서버의 agent.json에서 max_rate, max_duration, max_threads 값을 변경한 뒤 노드를 다시 시작할 수 있습니다.', '节点会拒绝超过这些上限的任务。以后也可以改服务器上 agent.json 里的 max_rate、max_duration、max_threads，改完重启节点。', 'The agent refuses jobs above these limits. You can change max_rate, max_duration and max_threads in agent.json on the server later, then restart the agent.'),
    ('요청 속도가 노드 상한을 초과했습니다', '速率超过节点上限', "the rate is over the agent's limit"),
    ('지속 시간이 노드 상한을 초과했습니다', '时长超过节点上限', "the duration is over the agent's limit"),
    ('스레드 수가 노드 상한을 초과했습니다', '线程数超过节点上限', "the thread count is over the agent's limit"),
    ('패킷 크기가 노드 상한을 초과했습니다', '数据包大小超过节点上限', "the packet size is over the agent's limit"),
    ('노드가 이 프로토콜을 지원하지 않습니다', '节点不支持这个协议', 'the agent does not support this protocol'),
    ('대상이 노드의 승인 목록에 없습니다', '目标不在节点的授权列表里', "the target is not on the agent's allow-list"),
    ('노드에서 이미 작업이 실행 중입니다', '节点上已经有任务在运行', 'a job is already running on the agent'),
    ('명령 시각이 노드 시계와 {#0}초 차이 나 노드에서 거부했습니다. 서버와 이 컴퓨터의 시스템 시간을 확인해 주세요', '命令时间和节点的时钟相差 {#0} 秒，节点拒绝了它；请检查服务器和本机的系统时间', "the command's time is {#0} s off the agent's clock, so it was refused; check the time on the server and on this computer"),
    ('서버 시계가 이 컴퓨터보다 약 {#0}분 빠릅니다. 5분 이상 차이가 나면 노드가 전송된 명령을 거부합니다.', '服务器时钟比本机快约 {#0} 分钟；相差超过 5 分钟时，节点会拒绝发来的命令。', "The server's clock is about {#0} min ahead of this computer's; beyond 5 minutes the agent refuses commands."),
    ('서버 시계가 이 컴퓨터보다 약 {#0}분 느립니다. 5분 이상 차이가 나면 노드가 전송된 명령을 거부합니다.', '服务器时钟比本机慢约 {#0} 分钟；相差超过 5 分钟时，节点会拒绝发来的命令。', "The server's clock is about {#0} min behind this computer's; beyond 5 minutes the agent refuses commands."),
    ('요청 속도는 0보다 커야 합니다', '速率必须大于 0', 'the rate must be more than 0'),
    ('지속 시간은 0보다 커야 합니다', '时长必须大于 0', 'the duration must be more than 0'),
    ('스레드 수는 0보다 커야 합니다', '线程数必须大于 0', 'the thread count must be more than 0'),
    ('패킷 크기는 0보다 커야 합니다', '数据包大小必须大于 0', 'the packet size must be more than 0'),
    ('상한 내에서 실행', '按上限运行', 'Run within limits'),
    (', ', '、', ', '),
    ('선택한 노드 모두 이 작업을 실행할 수 없습니다: ', '所选节点都不能运行这个任务：', 'None of the selected agents can run this job: '),
    ('; ', '；', '; '),
    ('이번 작업이 일부 노드의 상한을 초과하여 그대로 전송하면 노드에서 거부됩니다:', '这次任务超过了部分节点的上限，直接发送会被节点拒绝：', 'This job is over the limits of some agents, which would refuse it:'),
    ('각 노드의 상한 내에서 실행하거나, 취소 후 부하 테스트 페이지의 설정을 낮추거나, 서버의 agent.json에서 상한을 높인 뒤 노드를 다시 시작할 수 있습니다.', '可以按各节点的上限运行；也可以取消，调低压力测试页的设置，或在服务器的 agent.json 里调高上限后重启节点。', "Run it within each agent's limits, or cancel and lower the Stress page settings, or raise the limits in agent.json on the server and restart the agent."),
    ('노드 상한 초과', '超出节点上限', "Over the agents' limits"),
    ('취소됨: 작업이 노드 상한을 초과합니다.', '已取消：任务超出节点上限。', "Cancelled: the job is over the agents' limits."),
    ('상한 {#0} QPS · {#1}초 · 스레드 {#2}개', '上限 {#0} QPS · {#1} 秒 · {#2} 线程', 'Limits {#0} QPS · {#1} s · {#2} threads'),
    ('{#0} 프로토콜 미지원', '不支持 {#0} 协议', 'does not support {#0}'),
    ('속도 {#0} QPS(상한 {#1})', '速率 {#0} QPS（上限 {#1}）', 'rate {#0} QPS (limit {#1})'),
    ('지속 시간 {#0}초(상한 {#1})', '时长 {#0} 秒（上限 {#1}）', 'duration {#0} s (limit {#1})'),
    ('스레드 {#0}(상한 {#1})', '线程 {#0}（上限 {#1}）', 'threads {#0} (limit {#1})'),
    ('패킷 크기 {#0}바이트(상한 {#1})', '数据包 {#0} 字节（上限 {#1}）', 'packet size {#0} bytes (limit {#1})'),
    ('• {#0}: {#1}, 건너뜁니다', '• {#0}：{#1}，将跳过', '• {#0}: {#1}; it will be skipped'),
    ('…외 {#0}대, 전체 목록은 로그를 참조하세요', '……还有 {#0} 台，完整列表见日志', '…and {#0} more; the log lists them all'),
    ('노드 {#0}이(가) 상한 내에서 실행됩니다: {#1} QPS, {#2}초, 스레드 {#3}개', '节点 {#0} 按上限运行：{#1} QPS、{#2} 秒、{#3} 线程', 'Agent {#0} runs within its limits: {#1} QPS, {#2} s, {#3} threads'),
    ('서버 노드 {#0}에서 작업을 거부했습니다: {#1}', '服务器节点 {#0} 拒绝了任务：{#1}', 'Server node {#0} refused the job: {#1}'),
    ('노드 상한: 초당 최대 {#0}회 요청, 단일 작업 최대 {#1}초, 최대 {#2}개 스레드. 변경하려면 서버의 agent.json에서 max_rate, max_duration, max_threads를 수정한 뒤 노드를 다시 시작하세요.', '节点上限：每秒最多 {#0} 次请求，单个任务最长 {#1} 秒，最多 {#2} 个线程。要调整，就改服务器上 agent.json 里的 max_rate、max_duration、max_threads，然后重启节点。', 'Agent limits: at most {#0} requests per second, {#1} s per job and {#2} threads. To change them, edit max_rate, max_duration and max_threads in agent.json on the server, then restart the agent.'),
    ('삭제됨', '已删除', 'deleted'),
    ('선택 항목 삭제', '删除所选', 'Delete selected'),
    ('선택한 서버를 이 컴퓨터의 목록에서 삭제하며, 새로고침하거나 다시 시작해도 삭제 상태가 유지됩니다.', '从本机列表删除所选服务器，刷新或重启后保持删除。', "Remove selected servers from this computer's list, including after refresh or restart."),
    ('삭제된 항목 복원…', '恢复已删除…', 'Restore deleted…'),
    ('현재 제어 채널 목록으로 복원할 서버를 선택하세요.', '选择要恢复到当前控制通道列表的服务器。', "Choose servers to restore to the current control channel's list."),
    ('노드를 새로고침하세요', '请刷新节点', 'Refresh to load agents'),
    ("이 서버들을 이 컴퓨터의 목록에서 삭제하시겠습니까? 새로고침하거나 다시 시작해도 자동으로 다시 나타나지 않으며, '삭제된 항목 복원'으로 다시 추가할 수 있습니다.\n서버의 Agent와 실행 중인 작업은 계속 유지됩니다. 작업을 중지하려면 먼저 취소한 뒤 '서버 작업 중지'를 클릭하세요.", '确定从本机列表删除这些服务器？刷新和重启后不会自动出现，可通过“恢复已删除”重新添加。\n服务器上的 Agent 和正在运行的任务会继续运行；需要停止任务时请先取消并点击“停止服务器任务”。', "Remove these servers from this computer's list? They stay removed after refresh or restart. Use Restore deleted to add them again.\nThe Agent and any running jobs will continue on the server. To stop a job, cancel and use Stop server job first."),
    ('서버 삭제', '删除服务器', 'Delete servers'),
    ('삭제', '删除', 'Delete'),
    ('이 컴퓨터의 목록에서 서버 {#0}개를 삭제했습니다.', '已从本机列表删除 {#0} 个服务器。', "Deleted {#0} server(s) from this computer's list."),
    ('서버 삭제됨', '服务器已删除', 'Servers deleted'),
    ("'삭제된 항목 복원'으로 다시 추가할 수 있습니다.", '可通过“恢复已删除”重新添加。', 'Use Restore deleted to add them again.'),
    ('서버 {#0}개를 복원했습니다. 노드를 새로고침하는 중입니다.', '已恢复 {#0} 个服务器，正在刷新节点。', 'Restored {#0} server(s); refreshing agents.'),
    ('삭제된 서버 복원', '恢复已删除服务器', 'Restore deleted servers'),
    ('선택 항목 복원', '恢复所选', 'Restore selected'),
    ('복원할 서버 선택', '选择要恢复的服务器', 'Choose servers to restore'),
    ('복원 후 현재 제어 채널이 새로고침됩니다. 노드가 계속 실행 중이고 연결 가능한 경우 목록에 다시 표시됩니다.', '恢复后会刷新当前控制通道；节点仍在运行且连接可用时，将重新出现在列表中。', 'After restoring, the current control channel is refreshed. Running, reachable agents reappear in the list.'),
    ('외 서버 {#0}개', '另有 {#0} 个服务器', 'and {#0} more servers'),
    ('먼저 삭제할 서버를 선택하세요', '请先选择要删除的服务器', 'Select servers to delete first'),
    ('삭제 기록을 저장할 수 없습니다: {#0}', '无法保存删除记录：{#0}', 'Could not save deleted servers: {#0}'),
    ('복원 기록을 저장할 수 없습니다: {#0}', '无法保存恢复记录：{#0}', 'Could not save restored servers: {#0}'),
    ('MCP 서버(AI Agent)', 'MCP 服务器（AI Agent）', 'MCP Server (AI Agent)'),
    ('내장 HTTP MCP 서버 활성화', '启用内置 HTTP MCP 服务器', 'Enable built-in HTTP MCP server'),
    ('AI Agent(Claude, Codex, Antigravity 등)가 로컬 Streamable HTTP 인터페이스를 통해 FlowBench의 모든 기능을 호출할 수 있도록 허용합니다.', '允许 AI Agent（Claude、Codex、Antigravity 等）通过本地 Streamable HTTP 接口调用 FlowBench 的全部功能。', 'Allow AI agents (Claude, Codex, Antigravity, etc.) to call all FlowBench features over local Streamable HTTP.'),
    ('수신 포트', '监听端口', 'Listen port'),
    ('로컬 루프백 127.0.0.1에서만 수신합니다. 변경 시 서비스가 실행 중이면 자동으로 다시 시작됩니다.', '仅监听本机回环 127.0.0.1；修改后若服务运行中将自动重启。', 'Listens on loopback 127.0.0.1 only; restarts automatically if currently running.'),
    ('Bearer 액세스 토큰(선택 사항)', '可选 Bearer 访问令牌', 'Optional Bearer token'),
    ('무작위 생성', '随机生成', 'Generate'),
    ('액세스 토큰(선택 사항)', '访问令牌（可选）', 'Access token (optional)'),
    ('설정 시 HTTP MCP 클라이언트는 요청 헤더에 Authorization: Bearer <토큰>을 포함해야 합니다.', '配置后，HTTP MCP 客户端需在请求头携带 Authorization: Bearer <令牌>。', 'When set, HTTP MCP clients must send Authorization: Bearer <token>.'),
    ('stdio 설정 복사', '复制 stdio 配置', 'Copy stdio config'),
    ('HTTP 설정 복사', '复制 HTTP 配置', 'Copy HTTP config'),
    ('실행 중: ', '运行中：', 'Running: '),
    ('시작 실패: ', '启动失败：', 'Failed to start: '),
    ('활성화됨(시작 대기 중): ', '已启用（待启动）：', 'Enabled (pending start): '),
    ('실행 중이 아닙니다. 명령줄에서 python mcp_server.py를 실행하여 stdio 모드로 AI Agent에 직접 연결할 수도 있습니다.', '未运行。也可以直接通过命令行运行 python mcp_server.py 以 stdio 模式接入 AI Agent。', 'Stopped. You can also connect AI agents over stdio using: python mcp_server.py'),
    ('MCP 서버 시작됨', 'MCP 服务器已启动', 'MCP Server Started'),
    ('MCP 시작 실패', 'MCP 启动失败', 'MCP Start Failed'),
    ('MCP 서버 중지됨', 'MCP 服务器已停止', 'MCP Server Stopped'),
    ('내장 HTTP MCP 서비스가 종료되었습니다.', '内置 HTTP MCP 服务已关闭。', 'Built-in HTTP MCP server stopped.'),
    ('MCP 다시 시작 실패', 'MCP 重启失败', 'MCP Restart Failed'),
    ('액세스 토큰 생성됨', '已生成访问令牌', 'Token Generated'),
    ('새 MCP Bearer 액세스 토큰이 저장되었습니다.', '已保存新的 MCP Bearer 访问令牌。', 'Saved new MCP Bearer access token.'),
    ('MCP 설정 복사됨', '已复制 MCP 配置', 'MCP Config Copied'),
    ('{#0} 클라이언트 설정 JSON을 클립보드에 복사했습니다.', '已将 {#0} 客户端配置 JSON 复制到剪贴板。', 'Copied {#0} client configuration JSON to the clipboard.'),
    ('테마 전환 중...', '正在切换主题...', 'Switching theme...'),
    ('다크 모드 적용 중', '正在应用深色模式', 'Applying dark mode'),
    ('라이트 모드 적용 중', '正在应用浅色模式', 'Applying light mode'),
    ('테마 색상 적용 중...', '正在应用主题颜色...', 'Applying theme color...'),
    ('인터페이스 강조 색상 업데이트 중', '正在更新界面配色', 'Updating interface accent color'),
    ('Android 연동 앱 다운로드', '安卓伴侣应用下载', 'Android Companion App Download'),
    ('GitHub 저장소: {#0}', 'GitHub 仓库：{#0}', 'GitHub Repository: {#0}'),
    ('일시 중지', '暂停', 'Pause'),
    ('유효하지 않은 플러그인 ID', '无效的插件 ID', 'Invalid plugin ID'),
    ('SHA-256 체크섬이 없거나 유효하지 않습니다', '缺少或无效的 SHA-256 校验和', 'Missing or invalid SHA-256 checksum'),
    ('노드의 현재 엔진은 일시 중지/재개를 지원하지 않습니다(노드 또는 네이티브 엔진을 업데이트하세요)', '节点当前引擎不支持暂停/恢复（请升级节点或原生引擎）', 'the agent engine does not support pause/resume (update the agent or native engine)'),
    ('활성화하면 설치 패키지에 부팅 시 자동 실행 설정이 포함됩니다. 시작 스크립트를 처음 실행하면 자동 실행이 등록되며(Linux에서는 systemd 서비스 또는 crontab @reboot 자동 설치, Windows에서는 작업 스케줄러 또는 시작 프로그램 등록), 자동 실행 제거 스크립트도 함께 포함됩니다.', '开启后，安装包会包含开机自启配置：首次运行启动脚本会自动注册开机自启（Linux 自动安装 systemd 服务或 crontab @reboot，Windows 自动注册开机计划任务/启动项），并附带卸载自启脚本。', 'When enabled, the bundle includes boot auto-start: running the start script registers auto-start automatically (systemd service or crontab @reboot on Linux; Task Scheduler or Startup entry on Windows) and includes an uninstall script.'),
    ('계속', '继续', 'Resume'),
    ('부팅 시 자동 실행(활성화됨):\n- Windows: {#0}(또는 install-autostart.cmd)을 실행하면 자동 실행이 자동으로 등록됩니다(관리자 권한으로 실행 시 시스템 시작 작업 {#1} 생성, 일반 사용자는 로그온 작업/시작 프로그램 등록). 해제하려면 uninstall-autostart.cmd를 실행하세요.\n- Linux: ./{#2}(또는 ./install-autostart.sh)을 실행하면 systemd 서비스 {#3}이(가) 자동으로 등록 및 시작됩니다(systemd가 없으면 crontab @reboot에 등록). 해제하려면 ./uninstall-autostart.sh를 실행하세요.', '开机自启（已启用）：\n- Windows：运行 {#0}（或直接运行 install-autostart.cmd）会自动注册开机自启（管理员运行时创建系统启动任务 {#1}，普通用户创建登录自启任务/启动项）；需要取消时运行 uninstall-autostart.cmd。\n- Linux：运行 ./{#2}（或直接运行 ./install-autostart.sh）会自动注册并启动 systemd 服务 {#3}（无 systemd 时写入 crontab @reboot）；需要取消时运行 ./uninstall-autostart.sh。', 'Start on boot (enabled):\n- Windows: running {#0} (or install-autostart.cmd) registers auto-start automatically (an ONSTART scheduled task {#1} when run as administrator, or a logon task / Startup entry otherwise); run uninstall-autostart.cmd to remove it.\n- Linux: running ./{#2} (or ./install-autostart.sh) installs and starts the systemd service {#3} (or falls back to a crontab @reboot entry); run ./uninstall-autostart.sh to remove it.'),
    ('[오류] {#0}', '[错误] {#0}', '[error] {#0}'),
    ('서버 부팅 시 자동 실행', '服务器开机自启', 'Start server on boot'),
    ('FlowBench 올인원 서버 노드\n\n제어 URL: {#0}\n\nWindows: 압축을 해제한 뒤 windows 폴더에서 start-all.cmd를 마우스 오른쪽 버튼으로 클릭하여 관리자 권한으로 실행하고 방화벽에서 TCP 포트 {#1}을 허용하세요.\nLinux 스크립트는 Hub 상태 확인을 통과한 후 Agent를 시작합니다.\nLinux: 압축을 해제한 뒤 linux 폴더에서 chmod +x start-all.sh && ./start-all.sh를 실행하고 TCP 포트 {#2}을 허용하세요.\n시작이 완료되면 로컬 GUI의 서버 노드 페이지에서 노드 새로고침을 클릭하세요.\n로컬에 .ca.pem 인증서 파일도 함께 생성됩니다. GUI가 제어 측에 연결할 때 필요하므로 삭제하지 마세요.\n이 패키지는 무작위 자체 서명 인증서를 사용하며 사용자 본인의 서버 제어 평면 전용입니다.\n본인이 소유하거나 서면 승인을 받은 대상에만 테스트를 실행하세요.', 'FlowBench 一体化服务器节点\n\n控制地址：{#0}\n\nWindows：解压后进入 windows，右键以管理员运行 start-all.cmd，并允许防火墙端口 {#1}。\nLinux 脚本会等待 Hub 健康检查通过后再启动 Agent。\nLinux：解压后进入 linux，执行 chmod +x start-all.sh && ./start-all.sh，并放行 TCP {#2}。\n启动完成后，在本地 GUI 服务器节点页点击刷新节点。\n本地会同时生成 .ca.pem 证书文件；不要删除它，GUI 需要它连接控制端。\n这个包使用随机自签名证书，仅用于你自己的服务器控制面。\n只对你拥有或取得书面授权的目标执行测试。', 'FlowBench all-in-one server node\n\nControl URL: {#0}\n\nWindows: extract, open windows, run start-all.cmd as administrator, and allow TCP {#1}.\nLinux: extract, open linux, run chmod +x start-all.sh && ./start-all.sh, and open TCP {#2}. The script waits for the Hub health check before starting the Agent.\nAfter it starts, click Refresh agents in the local GUI.\nA .ca.pem certificate is generated beside the ZIP; keep it because the GUI needs it to connect.\nThis package uses a random self-signed certificate for your own control plane only.\nUse only targets you own or are authorized to test.'),
    ('서버 {#0}개 선택됨…', '已选 {#0} 个服务器…', '{#0} server(s) selected…'),
    ('일시 중지됨', '已暂停', 'paused'),
    ('알 수 없음', '未知', 'unknown'),
    ('일시 중지', '暂停', 'pause'),
    ('재개', '恢复', 'resume'),
    ('[폴링] {#0}', '[轮询] {#0}', '[poll] {#0}'),
    ('부팅 시 자동 실행 활성화됨: 서버에서 시작 스크립트를 실행하면 부팅 시 자동 실행이 자동으로 등록됩니다(제거 스크립트 포함).', '已开启开机自启：在服务器运行启动脚本即可自动注册开机自启（含卸载脚本）。', 'Start-on-boot enabled: running the start script on the server registers auto-start automatically (uninstall script included).'),
    ('릴레이 모드: {#0}을(를) 통해 중계되며 WAN 노드 참여를 지원합니다. 서버 배포나 공인 IP가 필요하지 않습니다.', '中继模式：通过 {#0} 中转，支持外网节点加入，无需部署服务器、无需公网 IP。', 'Relay mode: routed via {#0}, WAN nodes supported, no server setup needed.'),
    ('릴레이 모드: {#0}을(를) 통해 호스트에 자동 연결됩니다. 초대 코드만 입력하면 되며 호스트 주소는 입력할 필요가 없습니다.', '中继模式：自动通过 {#0} 连接主控，只需输入邀请码，无需填写主控地址。', 'Relay mode: auto-connect via {#0}, only the invite code is needed.'),
    ('현재 테스트(일시 중지됨)', '当前测试（已暂停）', 'Current Test (Paused)'),
    ('{#0}{#1}개 대상 · 진행률 {#2}% · QPS {#3} · 성공 {#4} / 실패 {#5}', '{#0}{#1} 个目标 · 进度 {#2}% · QPS {#3} · 成功 {#4} / 失败 {#5}', '{#0}{#1} target(s) · {#2}% · {#3} QPS · {#4} ok / {#5} failed'),
    ('{#0}{#1}% · QPS {#2} · 성공 {#3} / 실패 {#4}', '{#0}进度 {#1}% · QPS {#2} · 成功 {#3} / 失败 {#4}', '{#0}{#1}% · {#2} QPS · {#3} ok / {#4} failed'),
    ('모바일 연동', '手机互联', 'Mobile Companion'),
    ('현재 GitHub 계정이 이 플러그인의 게시자가 아닙니다', '当前 GitHub 账号不是该插件的发布者', 'GitHub account is not the plugin publisher'),
    ('PR 생성 실패({#0}): {#1}', '创建 PR 失败（{#0}）：{#1}', 'PR creation failed ({#0}): {#1}'),
    ('plugins-index.json을 찾을 수 없습니다', '未找到 plugins-index.json', 'plugins-index.json not found'),
    ('인덱스에서 플러그인 {#0}을(를) 찾을 수 없습니다', '在索引中未找到插件 {#0}', 'Plugin {#0} not found in index'),
    ('네트워크', '网络', 'Network'),
    ('현재 온라인', '当前在线', 'Online now'),
    ('아직 활동 기록 없음', '尚无活动记录', 'No activity yet'),
    ('{#0}초 전', '{#0} 秒前', '{#0}s ago'),
    ('{#0}분 전', '{#0} 分钟前', '{#0}m ago'),
    ('FlowBench Android 앱과 연결하여 휴대폰에서 이 PC 및 서버 노드 상태를 실시간으로 확인하고 작업 시작, 일시 중지, 중지를 원격으로 제어할 수 있습니다. 두 기기는 동일한 LAN에 있거나 Tailscale 등의 가상 네트워크로 연결되어 있어야 합니다(본 소프트웨어는 내장 터널링 서비스를 제공하지 않습니다).', '连接 FlowBench 安卓客户端，在手机上实时查看本机及服务器节点状态，并远程控制任务的启动、暂停与停止。两台设备需位于同一局域网，或通过 Tailscale 等组网工具互联（本软件不提供内网穿透服务）。', 'Pair with the FlowBench Android app to monitor this PC and server agents and remotely start, pause, or stop tasks. Both devices must share the same LAN or a virtual LAN such as Tailscale (no built-in tunneling is provided).'),
    ('Windows 방화벽 허용', '放行 Windows 防火墙', 'Allow in Windows Firewall'),
    ('페어링 코드 새로고침', '刷新配对码', 'New Pairing Code'),
    ("팁: 휴대폰으로 스캔한 뒤 연결되지 않으면 두 기기가 같은 Wi-Fi/LAN 또는 Tailscale 네트워크에 연결되어 있는지 확인하고, 위의 'Windows 방화벽 허용'을 클릭하세요.", '提示：如果手机扫描后无法连接，请确认两台设备已接入同一 Wi-Fi / 局域网或同一 Tailscale 网络，并点击上方“放行 Windows 防火墙”。', 'Tip: if Android cannot reach this PC after scanning, verify both devices share the same Wi-Fi/LAN or Tailscale network and allow the port in Windows Firewall.'),
    ('서비스 활성화 및 QR 코드 생성', '开启服务并生成二维码', 'Enable Service & Show QR'),
    ('페어링 코드 복사', '复制配对码', 'Copy Code'),
    ('주소 복사', '复制地址', 'Copy Address'),
    ('1. Android 기기에서 FlowBench 앱을 열고 설정 마법사를 시작합니다\n2. 위 QR 코드를 스캔하거나 주소와 페어링 코드를 수동으로 입력합니다\n3. 페어링이 완료되면 리소스 사용량, 진행률, 서버 노드를 실시간으로 확인하고 작업을 원격 제어할 수 있습니다', '1. 在安卓手机上打开 FlowBench 客户端并进入设置向导\n2. 扫描上方二维码，或手动输入地址与配对码\n3. 配对成功后即可实时查看占用、进度、服务器节点并远程控制任务', '1. Open FlowBench on your Android device and start the setup wizard\n2. Scan the QR code above, or enter the address and pairing code manually\n3. Once paired, monitor usage, progress, and server nodes, and control tasks remotely'),
    ('페어링된 Android 기기', '已配对的安卓设备', 'Paired Android Devices'),
    ('모두 제거', '全部移除', 'Revoke All'),
    ('페어링된 모바일 기기가 아직 없습니다. 위 서비스를 활성화한 뒤 FlowBench Android 앱으로 QR 코드를 스캔하여 연결하세요.', '尚未配对任何手机设备。开启上方服务并用 FlowBench 安卓版扫描二维码即可连接。', 'No Android devices paired yet. Enable the service above and scan the QR code from FlowBench Android.'),
    ('페어링 QR 코드 새로고침 중...', '正在刷新配对二维码...', 'Refreshing Pairing QR...'),
    ('새 페어링 코드를 생성하고 QR 코드를 다시 그리는 중', '正在生成新的配对码并重新绘制二维码', 'Generating a new pairing code and QR image'),
    ('페어링 코드 복사됨', '已复制配对码', 'Pairing Code Copied'),
    ('연결 주소 복사됨', '已复制连接地址', 'Address Copied'),
    ('페어링 코드 남은 유효 시간 {#0}:{#1}(페어링 후 자동 갱신)', '配对码有效期剩余 {#0}:{#1}（配对后自动刷新）', 'Pairing code expires in {#0}:{#1} (rotates after pairing)'),
    ('페어링된 Android 기기({#0})', '已配对的安卓设备（{#0}）', 'Paired Android Devices ({#0})'),
    ('페어링된 기기 제거', '移除已配对设备', 'Remove Paired Device'),
    ("'{#0}' 기기를 제거하시겠습니까? 제거하면 해당 기기의 접근 권한이 즉시 해제되며, 다시 연결하려면 QR 코드를 새로 스캔해야 합니다.", '确定移除设备“{#0}”？移除后该手机将立即失去访问权限，需要重新扫码配对。', 'Remove device “{#0}”? It will immediately lose access and must scan the QR code again to reconnect.'),
    ('모든 모바일 기기 제거', '移除全部手机设备', 'Revoke All Mobile Devices'),
    ('페어링된 모든 Android 기기를 제거하시겠습니까? 모든 기기에서 QR 코드를 다시 스캔하여 페어링해야 합니다.', '确定移除所有已配对的安卓设备？所有手机都需要重新扫码配对。', 'Remove all paired Android devices? Every phone will need to scan the QR code again.'),
    ('VPN / 가상 LAN', 'VPN / 虚拟局域网', 'VPN / Virtual LAN'),
    ('LAN', '局域网', 'LAN'),
    ('가상 어댑터', '虚拟网卡', 'Virtual'),
    ('사용자 지정', '自定义', 'Custom'),
    ('연동 서비스 설정', '连接服务设置', 'Companion Service'),
    ('모바일 연동 서비스 활성화', '启用手机互联服务', 'Enable Mobile Companion'),
    ('LAN 포트에서 FlowBench Android 앱의 페어링 및 제어 요청을 수신합니다.', '在局域网端口监听来自 FlowBench 安卓版的配对与控制请求。', 'Listen on a LAN port for pairing and control requests from FlowBench Android.'),
    ('Android 기기와 이 PC 간의 통신에 사용할 TCP 포트(기본값 18765)입니다. 변경 시 서비스가 실행 중이면 자동으로 다시 시작됩니다.', '手机与电脑通信使用的 TCP 端口（默认 18765）；修改后若服务运行中会自动重启。', 'TCP port used between Android and this PC (default 18765); restarts automatically if running.'),
    ('우선 네트워크 주소', '优先网络地址', 'Preferred address'),
    ('QR 코드에는 사용 가능한 모든 LAN 및 Tailscale 주소가 자동으로 포함되며, Android 앱은 여기에서 선택한 주소를 우선적으로 시도합니다.', '二维码会自动包含所有可用局域网与 Tailscale 地址，手机将优先尝试此处选中的地址。', 'The QR code includes all active LAN and Tailscale addresses; Android tries the selected one first.'),
    ('모바일 원격 작업 제어 허용', '允许手机远程控制任务', 'Allow remote task control'),
    ('활성화하면 페어링된 휴대폰에서 PC 및 서버 작업을 시작, 일시 중지, 재개, 중지할 수 있습니다. 비활성화하면 읽기 전용 모니터링만 가능합니다.', '开启后手机可启动、暂停、恢复和停止电脑及服务器任务；关闭后手机仅能只读监控。', 'When enabled, paired phones can start, pause, resume, and stop PC and server jobs; when off, phones are read-only.'),
    ('모바일 원격 PC 종료 허용', '允许手机远程关闭电脑', 'Allow remote PC shutdown'),
    ('활성화하면 페어링된 휴대폰에서 추가 확인 후 이 PC를 원격으로 종료할 수 있습니다(원격 작업 제어가 함께 활성화되어 있어야 합니다).', '开启后已配对手机可在二次确认后远程关闭此电脑（需同时开启远程控制）。', 'When enabled, paired phones can shut down this PC after confirmation (requires remote control).'),
    ('QR 스캔으로 모바일 연결', '扫码连接手机', 'Scan to Pair'),
    ('Android 페어링 완료', '手机配对成功', 'Android Paired'),
    ('연결된 기기: {#0}', '已连接设备：{#0}', 'Connected device: {#0}'),
    ('자동 선택(권장)', '自动选择（推荐）', 'Auto (recommended)'),
    ('모바일 연동 시작 중...', '正在开启手机互联...', 'Starting Mobile Companion...'),
    ('LAN 포트를 바인딩하고 페어링 QR 코드를 생성하는 중', '正在绑定局域网端口并生成配对二维码', 'Binding LAN port and generating pairing QR code'),
    ('모바일 연동 중지 중...', '正在停止手机互联...', 'Stopping Mobile Companion...'),
    ('LAN 수신 포트를 닫는 중', '正在关闭局域网监听端口', 'Closing LAN listening port'),
    ('수신 포트 전환 중...', '正在切换监听端口...', 'Switching Listen Port...'),
    ('포트 {#0}을(를) 다시 바인딩하고 QR 코드를 업데이트하는 중', '正在重新绑定端口 {#0} 并更新二维码', 'Rebinding port {#0} and refreshing QR code'),
    ("TCP 포트 {#0} 방화벽 허용을 요청했습니다(관리자 권한 확인 창이 표시되면 '예'를 클릭하세요).", '已请求放行 TCP 端口 {#0}（如弹出管理员授权窗口请点击“是”）。', 'Requested firewall rule for TCP port {#0} (confirm the UAC prompt if shown).'),
    ('Windows 방화벽 인바운드 허용 규칙(TCP {#0})을 추가했습니다.', '已添加 Windows 防火墙放行规则（TCP {#0}）。', 'Added Windows Firewall inbound rule for TCP port {#0}.'),
    ('방화벽 허용', '防火墙放行', 'Firewall Rule'),
    ('방화벽 자동 허용 실패', '未能自动放行防火墙', 'Firewall Rule Failed'),
    ('Windows 방화벽에서 인바운드 TCP 포트 {#0}을(를) 수동으로 허용해 주세요({#1}).', '请手动在 Windows 防火墙中允许入站 TCP 端口 {#0}（{#1}）。', 'Please manually allow inbound TCP port {#0} in Windows Firewall ({#1}).'),
    ('서비스 중지됨', '服务未运行', 'Service Stopped'),
    ('먼저 모바일 연동 서비스를 활성화하세요.', '请先启用手机互联服务。', 'Enable the Mobile Companion service first.'),
    ('모바일 연동 서비스를 활성화하면\n여기에 페어링 QR 코드가 표시됩니다', '开启手机互联服务后\n将在此显示配对二维码', 'Enable Mobile Companion\nto display the pairing QR code'),
    ('서비스가 시작되지 않음', '服务未启动', 'Service is stopped'),
    ('LAN IP가 감지되지 않았습니다. 네트워크 연결을 확인하세요(포트 {#0})', '未检测到局域网 IP，请检查网络连接（端口 {#0}）', 'No LAN IP detected; check network adapters (port {#0})'),
    ('서비스 시작 실패', '服务启动失败', 'Failed to Start'),
    ('모바일 연동 서비스 시작됨', '手机互联服务已启动', 'Mobile Companion Started'),
    ('포트 {#0}에서 수신 중입니다. Android 앱으로 QR 코드를 스캔하여 페어링할 수 있습니다.', '正在监听端口 {#0}，可用安卓端扫码配对。', 'Listening on port {#0}; ready to pair from Android.'),
    ('실행 중이 아닙니다. 활성화하면 LAN / Tailscale 주소에서 FlowBench Android의 QR 페어링을 대기합니다.', '未运行。开启后会在局域网 / Tailscale 地址上等待手机扫码配对。', 'Stopped. Enable to accept LAN / Tailscale pairing from FlowBench Android.'),
    ('사용 가능한 주소: ', '可用地址：', 'Addresses: '),
    ('제거', '移除', 'Remove'),
    ('온라인', '在线', 'Online'),
    ('페어링됨', '已配对', 'Paired'),
    ('포트 전환 실패', '端口切换失败', 'Port Change Failed'),
    ('작업 실패', '操作失败', 'Operation Failed'),
    ('모바일 연동 서비스 중지됨', '手机互联服务已停止', 'Mobile Companion Stopped'),
    ('모바일 연동 연결 요청 수신을 중지했습니다.', '已停止接收手机连接请求。', 'Stopped accepting mobile companion connections.'),
    ('페어링 코드 새로고침됨', '配对码已刷新', 'Pairing Code Refreshed'),
    ('이전 QR 코드는 만료되었습니다. 새 QR 코드를 스캔하세요.', '旧的二维码已失效，请扫描新二维码。', 'Previous QR code invalidated; scan the new QR code.'),
    ('대상당 스레드 {#0}개 × 대상 {#1}개', '每目标 {#0} 个线程 × {#1} 个目标', '{#0} threads per target × {#1} target(s)'),
    ('대상당 상한 {#0} QPS × 대상 {#1}개(실측 속도가 아님).', '每目标上限 {#0} QPS × {#1} 个目标；并非实测速率。', '{#0} QPS cap per target × {#1} target(s); not a measured rate.'),
    ('부하 테스트 작업 재개', '恢复压测任务', 'Stress test resumed'),
    ('부하 테스트 작업 일시 중지', '暂停压测任务', 'Stress test paused'),
    ('일시 중지됨', '已暂停', 'Paused'),
    ('일시 중지됨 · 대상 {#0}개', '已暂停 · {#0} 个目标', 'Paused · {#0} targets'),
    ('FlowBench {#0} 다운로드 완료', 'FlowBench {#0} 已下载完成', 'FlowBench {#0} is ready'),
    ("오른쪽 상단의 파란색 '다시 시작하여 업데이트' 버튼을 클릭하면 다시 시작하고 업데이트를 설치합니다.", '点击右上角蓝色“重启以更新”按钮即可重启并安装更新。', 'Click the blue Restart to update button in the title bar to install.'),
    ('{#0} 백그라운드 다운로드 실패', '后台下载 {#0} 失败', 'Background download of {#0} failed'),
    ("새 버전 설치 파일이 백그라운드에서 다운로드되었습니다. '다시 시작하여 업데이트'를 클릭하면 즉시 설치하고 FlowBench를 다시 엽니다.", '新版安装包已在后台下载完成，点“重启以更新”将立即安装并重新打开 FlowBench。', 'The update is already downloaded in the background. Click Restart to update now.'),
    ('다시 시작하여 업데이트', '重启以更新', 'Restart to update'),
    ('오른쪽 상단 알림을 클릭하여 다시 시도하거나 브라우저에서 다운로드할 수 있습니다.', '点击右上角提示可重试或用浏览器下载。', 'Click the title bar pill to retry or open in browser.'),
    ("업데이트 패키지를 백그라운드에서 다운로드하고 있습니다. '진행 상황 보기'를 클릭해 다운로드 창을 열거나 FlowBench를 계속 사용할 수 있습니다.", '正在后台下载更新包，可点“查看进度”打开下载窗口，或继续使用 FlowBench。', 'The update is downloading in the background. Click View progress or keep using FlowBench.'),
    ('백그라운드 다운로드', '后台下载', 'Download in background'),
    ('진행 상황 보기', '查看进度', 'View progress'),
    ("'지금 업데이트'를 클릭하면 앱 내에서 바로 다운로드 및 설치하며, '백그라운드 다운로드'를 선택하면 백그라운드에서 다운로드한 뒤 제목 표시줄의 파란색 버튼을 눌러 다시 시작하여 업데이트할 수 있습니다.", '点“立即更新”在软件内下载并安装；点“后台下载”可在后台下载，完成后点击标题栏蓝色按钮重启更新。', 'Update now downloads and installs right away, or choose Download in background and click the blue title bar pill to restart when ready.'),
    ('일반', '常规', 'General'),
    ('창 및 시작', '窗口与启动', 'Window & startup'),
    ('시스템 트레이 상주, 시스템 시작 시 자동 실행, 페이지 전환 애니메이션', '托盘驻留、开机自启动、页面过渡动画', 'Tray behavior, launch at startup, page animations'),
    ('Windows 11 스타일 페이지 전환 및 카드 펼침 애니메이션 활성화', '启用 Windows 11 风格页面切换与卡片展开动画', 'Enable Windows 11-style page transition and card expand animations'),
    ('업데이트 및 네트워크 미러', '更新与网络镜像', 'Updates & mirror'),
    ('시작 시 자동 업데이트 확인, 중국 본토 미러(Gitee)', '启动时自动检查更新、中国大陆镜像（Gitee）', 'Auto-check for updates on launch, Mainland China mirror (Gitee)'),
    ('새 버전 발견 시 알림 표시 및 백그라운드 다운로드 지원', '发现新版本时弹窗提示，支持后台下载更新', 'Show notification when a new version is available, with background download support'),
    ('부하 테스트 및 엔진', '压测与引擎', 'Load testing & engine'),
    ('기본 부하 테스트 매개변수', '默认压测参数', 'Default test parameters'),
    ('동시 스레드, 타임아웃, 요청 속도 상한, 지속 시간, 패킷 크기', '并发线程、超时时间、速率上限、持续时间、报文大小', 'Concurrency, timeout, rate cap, duration, packet size'),
    ('고급', '高级', 'Advanced'),
    ('AI Agent(Claude, Codex, Antigravity 등)가 로컬 Streamable HTTP 또는 stdio를 통해 연결할 수 있도록 허용', '允许 AI Agent（Claude、Codex、Antigravity 等）通过本地 Streamable HTTP 或 stdio 接入', 'Allow AI agents (Claude, Codex, Antigravity, etc.) over local Streamable HTTP or stdio'),
    ('안전 기본 설정 내보내기/복원, 기본값 복원, 민감 정보 제외 진단 요약 복사', '导出/恢复安全偏好、恢复默认、复制脱敏诊断摘要', 'Export/restore safe preferences, reset defaults, copy diagnostics'),
    ('라이트 또는 다크 Fluent 테마 전환', '切换浅色或深色 Fluent 主题', 'Switch between light and dark Fluent theme'),
    ('자동: 네이티브 엔진이 있으면 사용하고, 없으면 Python 엔진을 사용합니다(HTTP/HTTPS에만 적용되며 TCP, UDP, ICMP 및 플러그인 프로토콜은 항상 Python 엔진을 사용합니다).', '自动：找到原生引擎就用它，否则用 Python 引擎（仅影响 HTTP/HTTPS；TCP、UDP、ICMP 和插件协议始终使用 Python 引擎）。', 'Auto uses the native engine when found, else Python (HTTP/HTTPS only; TCP, UDP, ICMP and plugins always use Python).'),
    ('{#0} 백그라운드 다운로드 중\n{#1}\n클릭하여 다운로드 진행 상황 보기', '正在后台下载 {#0}\n{#1}\n点击查看下载进度', 'Downloading {#0} in background\n{#1}\nClick to view progress'),
    ('다운로드 중 {#0}%', '正在下载 {#0}%', 'Downloading {#0}%'),
    ('업데이트 다운로드 중…', '正在下载更新…', 'Downloading…'),
    ('{#0} 다운로드 완료\n클릭하여 다시 시작 및 업데이트 설치', '{#0} 已下载完成\n点击重启并安装更新', '{#0} is ready\nClick to restart and install update'),
    ('업데이트 상태', '更新状态', 'Update status'),
    ('다운로드 서버에 연결 중…', '正在连接下载服务器…', 'Connecting…'),
    ('업데이트 다운로드 실패', '更新下载失败', 'Update failed'),
    ('{#0} 백그라운드 다운로드 실패\n클릭하여 다시 시도하거나 브라우저에서 다운로드', '后台下载 {#0} 失败\n点击重试或用浏览器下载', 'Background download of {#0} failed\nClick to retry or open in browser'),
    ('한국어 언어 팩', '韩语语言包', 'Korean Language Pack'),
    ('FlowBench의 인터페이스, 대화 상자 및 동적 알림을 한국어로 번역하며 라이트/다크 테마를 모두 지원합니다. 활성화 즉시 적용됩니다.', '将 FlowBench 的界面、对话框和动态提示转换为韩语，兼容深浅色主题；启用即生效。', 'Korean UI, dialogs and dynamic messages for FlowBench; supports light and dark themes.'),
    ('FlowBench의 인터페이스, 대화 상자 및 동적 알림을 일본어로 번역하며 라이트/다크 테마를 모두 지원합니다. 활성화 즉시 적용됩니다.', '将 FlowBench 的界面、对话框和动态提示转换为日语，兼容深浅色主题；启用即生效。', 'Japanese UI, dialogs and dynamic messages for FlowBench; supports light and dark themes.'),
    ('FlowBench 인터페이스 텍스트를 중국어(번체)로 즉시 변환합니다(활성화 즉시 적용, 재시작 불필요). 비활성화 후 다시 시작하면 중국어(간체)로 복원됩니다.', '將 FlowBench 界面文字即時轉換為繁體中文（啟用即生效，無需重啟）；停用並重啟後恢復簡體。', 'Converts the FlowBench UI to Traditional Chinese instantly; disable and restart to revert.'),
    ('중국어(번체) 언어 팩', '繁體中文語言包', 'Traditional Chinese Language Pack'),
    ('러시아어 언어 팩', 'Русский язык', 'Russian Language Pack'),
    ('FlowBench 인터페이스의 완전한 러시아어 번역입니다. 활성화 즉시 적용됩니다.', 'Полный русский перевод интерфейса FlowBench; применяется сразу.', 'Complete Russian translation of the FlowBench interface; applies immediately.'),
]
_EXTRA = {
    'Korean Language Pack': '한국어 언어 팩',
    '韩语语言包': '한국어 언어 팩',
    'Japanese Language Pack': '일본어 언어 팩',
    '日语语言包': '일본어 언어 팩',
    'Russian Language Pack': '러시아어 언어 팩',
    'Русский язык': '러시아어 언어 팩',
    'Traditional Chinese Language Pack': '중국어(번체) 언어 팩',
    '繁體中文語言包': '중국어(번체) 언어 팩',
    'English': '영어',
    'On': '켜짐',
    'Off': '꺼짐',
    '开启': '켜짐',
    '关闭': '닫기',
    '开': '켜짐',
    '关': '꺼짐',
    'Open': '열기',
    'Save': '저장',
    'Save As': '다른 이름으로 저장',
    '&Open': '열기(&O)',
    '&Save': '저장(&S)',
    '&Cancel': '취소(&C)',
    '&Yes': '예(&Y)',
    '&No': '아니요(&N)',
    'Cut': '잘라내기',
    'Copy': '복사',
    'Paste': '붙여넣기',
    'Undo': '실행 취소',
    'Redo': '다시 실행',
    'Select All': '모두 선택',
    'Delete': '삭제',
    'Cancel': '취소',
    'Close': '닫기',
    'Minimize': '최소화',
    'Maximize': '최대화',
    'Restore': '복원',
    'Show navigation menu': '탐색 메뉴 표시',
    'Navigation': '탐색',
    'Back': '뒤로',
    'More': '더 보기',
    'Original': '원래 색상',
    'New': '새 색상',
    'Apply': '적용',
    'Help': '도움말',
    'Browse': '찾아보기',
}
_DISCLAIMER = (
    '이 도구는 본인이 소유하고 있거나 서면으로 테스트 승인을 받은 대상의 성능 테스트 전용입니다.\n'
    '\n'
    '1. 승인 없이 타인의 시스템에 부하 테스트를 수행하는 행위는 대부분의 관할권에서 불법입니다.\n'
    '2. 요청 속도와 동시 실행 수가 대상 시스템의 처리 용량을 초과하지 않도록 주의하세요.\n'
    '3. 모든 테스트 작업은 감사 로그에 기록됩니다.\n'
    '4. 이 도구의 사용으로 발생하는 모든 결과에 대한 책임은 전적으로 사용자에게 있습니다.\n'
    '\n'
    '계속 진행하면 위 약관을 읽고 이해했으며 이에 동의한 것으로 간주됩니다.'
)
_SLOT = re.compile(r"\{#(\d+)\}")
_EXACT = {}
_PAIRS = {}
_TEMPLATES = []
_UNITS = {"sec": "초", "秒": "초", "min": "분", "分钟": "분",
          "hour": "시간", "小时": "시간", "day": "일", "天": "일"}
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


for _korean, _chinese, _english in _RESOURCES:
    if not _SLOT.search(_chinese) and not _SLOT.search(_english):
        _PAIRS[(_chinese, _english)] = _korean
    for _source in (_chinese, _english):
        if _SLOT.search(_source):
            if _source != _korean and re.search(r"\w", _SLOT.sub("", _source)):
                _TEMPLATES.append((_pattern(_source), _korean, len(_SLOT.sub("", _source))))
        else:
            _EXACT.setdefault(_source, _korean)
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
    for pattern, korean, _length in _TEMPLATES:
        match = pattern.fullmatch(value)
        if match:
            return _render(korean, match.groupdict())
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
                "On": "켜짐", "Off": "꺼짐", "开启": "켜짐", "关闭": "꺼짐"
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

    def korean_l(chinese, english):
        direct = _PAIRS.get((chinese, english))
        if direct is not None:
            return direct
        for source in (english, chinese):
            translated = translate(source)
            if translated != source:
                return translated
        return original_l(chinese, english)

    def korean_text(value):
        if isinstance(value, (tuple, list)) and len(value) == 2:
            return korean_l(str(value[0]), str(value[1]))
        return translate(original_text(value))

    def korean_disclaimer():
        return _DISCLAIMER

    class KoreanTranslator(QTranslator):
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
    i18n.L = korean_l
    plugins_module._i18n_text = korean_text
    disclaimer_module._disclaimer_text = korean_disclaimer
    _swap_refs(original_l, korean_l)
    _swap_refs(original_text, korean_text)
    _swap_refs(original_disclaimer, korean_disclaimer)
    _patched = True
    application = QApplication.instance()
    if application is not None:
        _qt_translator = KoreanTranslator(application)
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
    name = ("韩语语言包", "Korean Language Pack")
    title = "한국어 언어 팩"
    version = "1.0.0"
    author = "FlowBench"
    description = (
        "将 FlowBench 的界面、对话框和动态提示转换为韩语，兼容深浅色主题；启用即生效。",
        "Korean UI, dialogs and dynamic messages for FlowBench; supports light and dark themes."
    )
    icon = "LANGUAGE"
    category = "ui"

    def on_load(self, ctx):
        from app.services.plugins import plugin_manager

        for record in plugin_manager.records():
            if record.pid in ("japanese", "russian", "zh_tw") and record.plugin is not None:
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
        card_layout.addWidget(SubtitleLabel("한국어 언어 팩", card))
        for text in (
            "한국어 인터페이스가 활성화되었습니다. 새 대화 상자와 동적 알림도 한국어로 표시됩니다.",
            "라이트 테마와 다크 테마를 모두 지원합니다. 사용자 입력, 연결 대상 및 테스트 설정은 변경되지 않습니다.",
            "아직 반영되지 않은 표시가 있다면 아래 버튼으로 새로고침할 수 있습니다. 원래 언어로 되돌리려면 이 플러그인을 비활성화한 뒤 다시 시작하세요.",
            "다른 언어 팩과 동시에 활성화하지 마세요."
        ):
            label = BodyLabel(text, card)
            label.setWordWrap(True)
            card_layout.addWidget(label)
        button = PrimaryPushButton("표시 새로고침", card)

        def refresh():
            convert_ui()
            InfoBar.success("새로고침 완료", "한국어 표시를 새로고침했습니다.", parent=widget.window(), duration=2500)

        button.clicked.connect(refresh)
        card_layout.addWidget(button)
        layout.addWidget(card)
        layout.addStretch(1)
        return widget
