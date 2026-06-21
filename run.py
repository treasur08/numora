import subprocess
import time
import sys

def start_bot():
    print("Starting Telegram Bot...")
    return subprocess.Popen([sys.executable, "bot.py"])

def start_app():
    print("Starting FastAPI App...")
    return subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--reload", "--port", "8000"])

def start_scheduler():
    print("Starting Scheduler...")
    return subprocess.Popen([sys.executable, "scheduler.py"])

if __name__ == "__main__":
    processes = []
    try:
        processes.append(start_app())
        processes.append(start_bot())
        processes.append(start_scheduler())
        
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Shutting down...")
        for p in processes:
            p.terminate()
