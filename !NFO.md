Запусти из папки проекта:

  cd /home/alex/dev/liquidator
  nohup .venv/bin/python -u main.py > runtime.out.log 2> runtime.err.log < /dev/null & disown

  Проверить, что работает:

  ps aux | grep '[m]ain.py'
  tail -f runtime.out.log

Он уже работает в фоне и не должен завершиться при закрытии VS Code.

  Для контроля логов:

  tail -f runtime.out.log
  tail -f runtime.err.log

  Если нужно остановить:

  kill 555282

## прочитай
APP_CONTEXT.md ARCHITECTURE.md README.md 

 .venv/bin/python -u main.py

 ## DEMO MODE
 
2. Запусти заново в demo mode:

    DEMO_MODE=true .venv/bin/python scripts/seed_demo_data.py --reset
    DEMO_MODE=true .venv/bin/python -u main.py


Проверка ДЕМО

.venv/bin/python scripts/demo_check.py


  ЗАПУСК БЕЗ ДЕМО

  2. Запусти без DEMO_MODE=true:

  cd /home/alex/dev/liquidator
  .venv/bin/python -u main.py



