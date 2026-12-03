# run.py — zapusk servera dlya razrabotki
import uvicorn

if __name__ == "__main__":
    # 0.0.0.0 — chtoby telefon v toj zhe Wi-Fi tozhe mog dostuchatsya
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
