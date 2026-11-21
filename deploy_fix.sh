#!/bin/bash
# 修复脚本：正确的 supervisorctl 调用 + 诊断路由数量 + pandas 钉版 + 启动
set -e
APP=/home/uppcoder/app
ENV_PY=/home/uppcoder/app/.pixi/envs/web-fastapi/bin/python3.13
SUPCTL="/opt/pixi/.pixi/envs/default/bin/supervisorctl -c /home/uppcoder/.config/supervisord.conf"

echo "==> [1/6] 停止 framework"
$SUPCTL stop framework || true

echo "==> [2/6] 诊断：确认导入的是我们的 app 并列出路由"
cd $APP
$ENV_PY -c "
import app.main as m
print('module file:', m.__file__)
print('route count:', len(m.app.routes))
for r in m.app.routes:
    print('  ', getattr(r, 'methods', ''), getattr(r, 'path', r))
"

echo "==> [3/6] pandas 钉回 2.x（3.x 有破坏性变更）"
$ENV_PY -m pip install --quiet --disable-pip-version-check 'pandas>=2.2.3,<3'
$ENV_PY -c "import pandas; print('pandas:', pandas.__version__)"
$ENV_PY -c "import numpy; print('numpy:', numpy.__version__)"

echo "==> [4/6] 再次导入自检"
$ENV_PY -c "from app.main import app; print('import OK, routes:', len(app.routes))"

echo "==> [5/6] 启动 framework"
$SUPCTL start framework

echo "==> [6/6] 状态与冒烟"
sleep 8
$SUPCTL status
echo '--- /ping ---'
curl -s -m 5 http://127.0.0.1:8000/ping || echo '(ping 无响应)'
echo
echo '--- 最近日志 ---'
tail -15 ~/log/framework-stderr.log 2>/dev/null
tail -15 ~/log/framework-stdout.log 2>/dev/null
