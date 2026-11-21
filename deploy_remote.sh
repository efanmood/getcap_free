#!/bin/bash
# getcap_free 远程部署脚本（通过 ssh bash -s 在目标容器内执行）
set -e
APP=/home/uppcoder/app
ENV_PY=/home/uppcoder/app/.pixi/envs/web-fastapi/bin/python3.13
SUPCTL=/opt/pixi/.pixi/envs/default/bin/supervisorctl

echo "==> [1/7] 提取平台注入的 DATABASE_URL（写入文件，不回显）"
DBURL=$(tr '\0' '\n' < /proc/1/environ 2>/dev/null | grep '^DATABASE_URL=' | cut -d= -f2- || true)
if [ -z "$DBURL" ]; then
  for p in $(pgrep -f 'uvicorn' 2>/dev/null); do
    DBURL=$(tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep '^DATABASE_URL=' | cut -d= -f2- || true)
    [ -n "$DBURL" ] && break
  done
fi
if [ -z "$DBURL" ]; then
  echo "警告: 未找到 DATABASE_URL，应用启动后需手动配置数据库"
else
  echo "已找到 DATABASE_URL（主机: $(echo "$DBURL" | sed -E 's|.*@([^:/]+).*|\1|')，方言将归一化为 psycopg3）"
fi

echo "==> [2/7] 停止 framework"
$SUPCTL stop framework || true

echo "==> [3/7] 备份 starter 并部署新代码"
mkdir -p ~/backup-starter
cp -f $APP/main.py $APP/requirements.txt ~/backup-starter/ 2>/dev/null || true
cd $APP
rm -f main.py requirements.txt startup-app.sh
rm -rf __pycache__ app
tar xzf ~/tmp/getcap_backend.tar.gz
echo "部署后目录:"
ls $APP

echo "==> [4/7] 写 .env"
mkdir -p logs
cat > $APP/.env <<EOF
DEBUG=false
HOST=0.0.0.0
PORT=8000
DATA_UPDATE_INTERVAL=900
CACHE_TTL=300
LOG_LEVEL=INFO
LOG_FILE=logs/app.log
CORS_ORIGINS=["http://localhost:3000", "http://localhost:5173"]
SECRET_KEY=$(head -c 24 /dev/urandom | base64)
EOF
[ -n "$DBURL" ] && echo "DATABASE_URL=$DBURL" >> $APP/.env
chmod 600 $APP/.env
echo ".env 已写入 $(wc -l < $APP/.env) 行（密钥不回显）"

echo "==> [5/7] 写 startup-app.sh 并安装缺失依赖"
cat > $APP/startup-app.sh <<'EOF'
#!/bin/bash
cd /home/uppcoder/app
mkdir -p logs
exec /home/uppcoder/app/.pixi/envs/web-fastapi/bin/python3.13 -m uvicorn app.main:app --host 0.0.0.0 --port 8000
EOF
chmod +x $APP/startup-app.sh

$ENV_PY -m ensurepip --upgrade >/dev/null 2>&1 || echo "ensurepip 异常（继续尝试 pip）"
$ENV_PY -m pip install --quiet --disable-pip-version-check -r $APP/requirements.txt
echo "关键依赖确认:"
$ENV_PY -m pip list 2>/dev/null | grep -iE '^(sqlalchemy|pandas|numpy|structlog|python-binance|redis|schedule|aiohttp|psycopg)' || true

echo "==> [6/7] 导入自检（不连数据库不启动服务）"
cd $APP && $ENV_PY -c "from app.main import app; print('app import OK, routes:', len(app.routes))"

echo "==> [7/7] 启动 framework"
$SUPCTL start framework
sleep 8
$SUPCTL status
echo "==> 部署脚本执行完毕。应用日志: ~/log/framework-stdout.log / framework-stderr.log"
