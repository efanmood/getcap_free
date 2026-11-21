#!/bin/bash
# 修复脚本2：重建 kline_data 表（bigint 时间戳）并重启验证
set -e
APP=/home/uppcoder/app
ENV_PY=/home/uppcoder/app/.pixi/envs/web-fastapi/bin/python3.13
SUPCTL="/opt/pixi/.pixi/envs/default/bin/supervisorctl -c /home/uppcoder/.config/supervisord.conf"

echo "==> [1/5] 停止 framework"
$SUPCTL stop framework

echo "==> [2/5] 删除 int4 时间戳的旧 kline_data 表"
cd $APP
$ENV_PY -c "
from app.database import engine
from sqlalchemy import text
with engine.connect() as conn:
    conn.execute(text('DROP TABLE IF EXISTS kline_data'))
    conn.commit()
print('kline_data 已删除（其余表保留）')
"

echo "==> [3/5] 重启 framework（lifespan 自动建表 + 首次拉取全市场数据）"
$SUPCTL start framework
echo "等待首次数据拉取..."
sleep 50
$SUPCTL status | grep framework

echo "==> [4/5] 验证接口与数据"
curl -s -m 10 http://127.0.0.1:8000/ping && echo
curl -s -m 30 "http://127.0.0.1:8000/api/v1/symbols" | head -c 300; echo
$ENV_PY -c "
from app.database import engine
from sqlalchemy import text
with engine.connect() as conn:
    n_sym = conn.execute(text('SELECT COUNT(*) FROM symbols')).scalar()
    n_k = conn.execute(text('SELECT COUNT(*) FROM kline_data')).scalar()
    print(f'DB: symbols={n_sym} 条, kline_data={n_k} 条')
"

echo "==> [5/5] 日志尾部"
echo '--- stdout ---'; tail -6 ~/log/framework-stdout.log
echo '--- stderr ---'; tail -6 ~/log/framework-stderr.log
