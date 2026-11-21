#!/usr/bin/env bash
# 构建前端并打包进后端单应用（1 App 免费套餐模式）
# 用法：在项目根目录执行  bash build_frontend.sh
set -e

cd "$(dirname "$0")/frontend"

echo "==> 安装前端依赖..."
npm install

echo "==> 构建前端 (vue-tsc + vite build)..."
npm run build

echo "==> 复制构建产物到 backend/app/static/..."
rm -rf ../backend/app/static
mkdir -p ../backend/app/static
cp -r dist/* ../backend/app/static/

echo "==> 完成。后端启动后将同源托管前端页面（http://<host>:8000/）"
