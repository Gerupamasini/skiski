import threading
import webbrowser

import uvicorn

if __name__ == "__main__":
    threading.Timer(2, webbrowser.open, ["http://127.0.0.1:8765"]).start()
    uvicorn.run("skiai.server:app", host="127.0.0.1", port=8765, log_level="warning")
