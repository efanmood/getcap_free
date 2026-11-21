#!/bin/bash
# 网络恢复后自动完成前端部署（本地运行，轮询 SSH 连通性）
HOST=vbdjl658@vbdjl658-fastapi-getcap.apps-6.websson.cloud
KEY=~/.ssh/uppcoder_getcap

for i in $(seq 1 30); do
  echo "[$(date +%H:%M:%S)] 第 $i 次尝试..."
  if ssh -i $KEY -o BatchMode=yes -o ConnectTimeout=20 -p 2222 $HOST "echo ok" 2>/dev/null | grep -q ok; then
    echo "==> SSH 恢复，开始上传前端产物"
    scp -i $KEY -P 2222 ~/getcap_dist.tar.gz $HOST:~/tmp/ || { echo "scp 失败"; exit 1; }
    ssh -i $KEY -o BatchMode=yes -p 2222 $HOST 'bash -s' << 'EOF'
set -e
cd ~/app/app
rm -rf static assets index.html
mkdir -p static
tar xzf ~/tmp/getcap_dist.tar.gz -C static
echo "static 内容:"
ls static/
/opt/pixi/.pixi/envs/default/bin/supervisorctl -c /home/uppcoder/.config/supervisord.conf restart framework
sleep 8
echo "=== 首页 ==="
curl -s -m 10 http://127.0.0.1:8000/ | head -c 200
echo
JS=$(ls static/assets/ | grep '\.js$' | head -1)
curl -s -o /dev/null -w "assets JS($JS): %{http_code}\n" -m 10 "http://127.0.0.1:8000/assets/$JS"
curl -s -o /dev/null -w "SPA深路由: %{http_code}\n" -m 10 http://127.0.0.1:8000/analysis/BTCUSDT
echo "=== framework 状态 ==="
/opt/pixi/.pixi/envs/default/bin/supervisorctl -c /home/uppcoder/.config/supervisord.conf status | grep framework
EOF
    echo "==> 前端部署完成"
    exit 0
  fi
  sleep 90
done
echo "==> 30 次重试后仍无法连接。请检查平台面板后手动执行 README_DEPLOY.md 中的前端上传步骤。"
exit 1
