#!/usr/bin/env bash
# run.sh — запускает бота и вебхук-сервер одновременно

set -e

echo "🔭 SOL Wallet Tracker — запуск..."

# Устанавливаем зависимости если нужно
if ! python -c "import telegram" 2>/dev/null; then
  echo "📦 Устанавливаем зависимости..."
  pip install -r requirements.txt
fi

# Запускаем оба процесса
python bot/bot.py &
BOT_PID=$!
echo "✅ Бот запущен (PID $BOT_PID)"

python webhook/webhook_server.py &
WH_PID=$!
echo "✅ Webhook сервер запущен (PID $WH_PID)"

echo ""
echo "🟢 Всё работает! Ctrl+C для остановки."

# Ждём и убиваем оба при Ctrl+C
trap "kill $BOT_PID $WH_PID 2>/dev/null; echo 'Stopped.'" EXIT
wait
