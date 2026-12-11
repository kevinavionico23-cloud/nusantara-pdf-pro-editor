import argparse
import uvicorn

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Jalankan NUSANTARA PDF PRO EDITOR sebagai aplikasi web.")
    parser.add_argument("--host", default="127.0.0.1", help="Gunakan 127.0.0.1 untuk lokal; 0.0.0.0 untuk jaringan/server.")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=False)
