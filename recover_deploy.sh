#!/bin/bash
# 一体化自愈部署：连通探测 → 体检部署物 → 按需完整重部署 → 前端上传 → 验证
# 平台重启后无论容器是否被重建都能收敛到正确状态
HOST=vbdjl658@vbdjl658-fastapi-getcap.apps-6.websson.cloud
KEY=~/.ssh/uppcoder_getcap
SSH_CMD="ssh -i $KEY -o BatchMode=yes -o ConnectTimeout=25 -p 2222 $HOST"
SCP_CMD="scp -i $KEY -P 2222"

for i in $(seq 1 40); do
  echo "[$(date +%H:%M:%S)] 第 $i 次探测..."
  if $SSH_CMD "echo ok" 2>/dev/null | grep -q ok; then
    echo "==> SSH 恢复，上传最新代码与前端产物"
    $SCP_CMD ~/getcap_backend.tar.gz $HOST:~/tmp/ || { echo "后端包上传失败"; exit 1; }
    $SCP_CMD ~/getcap_dist.tar.gz $HOST:~/tmp/ || { echo "前端包上传失败"; exit 1; }

    $SSH_CMD 'bash -s' << 'REMOTE'
set -e
APP=/home/uppcoder/app
PY=/home/uppcoder/app/.pixi/envs/web-fastapi/bin/python3.13
SUPCTL="/opt/pixi/.pixi/envs/default/bin/supervisorctl -c /home/uppcoder/.config/supervisord.conf"

echo "==> [体检] 部署物是否幸存"
NEED_FULL=0
[ -f $APP/app/main.py ] || { echo "  ✗ 代码丢失"; NEED_FULL=1; }
[ -f $APP/startup-app.sh ] || { echo "  ✗ startup-app.sh 丢失"; NEED_FULL=1; }
[ -f $APP/.env ] || { echo "  ✗ .env 丢失"; NEED_FULL=1; }
$PY -c "import pandas, sqlalchemy, structlog, redis, schedule, binance" 2>/dev/null || { echo "  ✗ 依赖丢失"; NEED_FULL=1; }

if [ "$NEED_FULL" = "1" ]; then
  echo "==> [重部署] 容器被重建，执行完整部署"
  $SUPCTL stop framework 2>/dev/null || true
  cd $APP
  rm -f main.py startup-app.sh
  rm -rf __pycache__ app
  tar xzf ~/tmp/getcap_backend.tar.gz

  if [ ! -f $APP/.env ]; then
    DBURL=$(tr '\0' '\n' < /proc/1/environ 2>/dev/null | grep '^DATABASE_URL=' | cut -d= -f2- || true)
    if [ -z "$DBURL" ]; then
      for p in $(pgrep -f 'python' 2>/dev/null); do
        DBURL=$(tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep '^DATABASE_URL=' | cut -d= -f2- || true)
        [ -n "$DBURL" ] && break
      done
    fi
    mkdir -p logs
    cat > $APP/.env <<ENVEOF
DEBUG=false
HOST=0.0.0.0
PORT=8000
DATA_UPDATE_INTERVAL=900
CACHE_TTL=300
LOG_LEVEL=INFO
LOG_FILE=logs/app.log
CORS_ORIGINS=["http://localhost:3000", "http://localhost:5173"]
SECRET_KEY=$(head -c 24 /dev/urandom | base64)
ENVEOF
    [ -n "$DBURL" ] && echo "DATABASE_URL=$DBURL" >> $APP/.env
    chmod 600 $APP/.env
    echo "  .env 已重建（DBURL来源: $( [ -n "$DBURL" ] && echo 平台注入 || echo 未找到 )）"
  else
    echo "  .env 保留"
  fi

  cat > $APP/startup-app.sh <<'SU'
#!/bin/bash
cd /home/uppcoder/app
mkdir -p logs
exec /home/uppcoder/app/.pixi/envs/web-fastapi/bin/python3.13 -m uvicorn app.main:app --host 0.0.0.0 --port 8000
SU
  chmod +x $APP/startup-app.sh

  $PY -m ensurepip --upgrade >/dev/null 2>&1 || true
  $PY -m pip install --quiet --disable-pip-version-check 'pandas>=2.2.3,<3' 'sqlalchemy>=2.0.23' 'numpy>=2.1' structlog redis schedule aiohttp python-binance
  echo "  依赖已安装"
else
  echo "==> [体检] 部署物完好，跳过重部署"
fi

echo "==> [前端] 部署静态产物"
cd $APP/app
rm -rf static
mkdir -p static
tar xzf ~/tmp/getcap_dist.tar.gz -C static
ls static/ | head -5

echo "==> [自检] 导入测试"
cd $APP && $PY -c "from app.main import app; print('import OK')"

echo "==> [启动] 重启 framework"
$SUPCTL restart framework
sleep 10

echo "==> [验证]"
curl -s -m 10 http://127.0.0.1:8000/ping && echo
curl -s -o /dev/null -w "  首页: %{http_code}\n" -m 15 http://127.0.0.1:8000/
JS=$(ls $APP/app/static/assets/ | grep '\.js$' | head -1)
curl -s -o /dev/null -w "  assets($JS): %{http_code}\n" -m 15 "http://127.0.0.1:8000/assets/$JS"
curl -s -o /dev/null -w "  SPA深路由: %{http_code}\n" -m 15 http://127.0.0.1:8000/analysis/BTCUSDT
curl -s -m 20 "http://127.0.0.1:8000/api/v1/symbols" | head -c 120; echo
$PY -c "
from app.database import engine
from sqlalchemy import text
with engine.connect() as conn:
    print('  DB: symbols =', conn.execute(text('SELECT COUNT(*) FROM symbols')).scalar(), ', kline_data =', conn.execute(text('SELECT COUNT(*) FROM kline_data')).scalar())
" 2>/dev/null || echo "  (DB查询暂缓，应用可能仍在首拉数据)"
echo "==> 全部完成"
REMOTE
    echo "==> 自愈部署流程结束"
    exit 0
  fi
  sleep 120
done
echo "==> 40 次探测后仍无法连接，请检查平台面板状态"
exit 1
