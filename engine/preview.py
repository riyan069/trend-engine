"""Make test videos in the cloud without posting anything: python -m engine.preview evergreen trend"""
import json
import os
import shutil
import sys
import traceback

os.environ["PREVIEW"] = "1"

from . import main, util, voice  # noqa: E402


def models():
    import requests
    r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", timeout=30,
                     params={"key": os.environ.get("GEMINI_API_KEY"), "pageSize": 200})
    return [m["name"].split("/")[-1] for m in r.json().get("models", []) if "tts" in m["name"]]


def run(wanted):
    ctl, out = util.control(), util.WORK / "preview"
    out.mkdir(parents=True, exist_ok=True)
    videos = util.load("videos.json", {})
    try:
        util.log("preview", "Voice models offered by Google", models=models(), known=voice.TTS_MODELS)
    except Exception as e:
        util.log("preview", f"Could not list voice models: {type(e).__name__}", "warn")
    failed, done = 0, []
    from .ai import newest_flash
    util.log("preview", "Writing models", models=newest_flash(os.environ.get("GEMINI_API_KEY")))
    for n, source in enumerate(wanted):
        try:
            if source == "story":
                from . import saga
                story = saga.write(ctl, float(os.environ.get("STORY_MINUTES", "3")))
                (out / f"{n}-story.json").write_text(json.dumps(story, ensure_ascii=False, indent=1), encoding="utf-8")
                res = saga.make("story-test", story, ctl)
                shutil.copy(res["file"], out / f"{n}-story.mp4")
                shutil.copy(res["cover"], out / f"{n}-story.jpg")
                continue
            if source == "countdown":
                from . import real
                theme, script, clips = real.countdown(ctl, "count-test", items=int(os.environ.get("ITEMS", "6")))
                (out / f"{n}-countdown.json").write_text(json.dumps({"theme": theme, "script": script, "clips": [
                    {k: str(v) if k in ("file", "small") else v for k, v in c.items()} for c in clips]}, ensure_ascii=False, indent=1), encoding="utf-8")
                shutil.copy(real.make("count-test", script, clips, ctl, "long")["file"], out / f"{n}-countdown.mp4")
                continue
            if source == "real":
                from . import real
                name = f"real-test-{n}"
                subject, script, clips = real.story(ctl, name, done)
                done.append(subject["subject"])
                (out / f"{n}-real.json").write_text(json.dumps({"subject": subject, "script": script, "clips": [
                    {k: str(v) if k in ("file", "small") else v for k, v in c.items()} for c in clips]}, ensure_ascii=False, indent=1), encoding="utf-8")
                shutil.copy(real.make(name, script, clips, ctl)["file"], out / f"{n}-real.mp4")
                continue
            pick, script = main.evergreen_story(ctl, videos) if source == "evergreen" else main.trend_story(ctl, videos, None, "short")
            if not pick:
                raise RuntimeError("no story found")
            res = main.publish(ctl, videos, "short", pick, script)
            shutil.copy(res["file"], out / f"{n}-{source}.mp4")
            shutil.copy(res["thumb"], out / f"{n}-{source}.jpg")
            (out / f"{n}-{source}.json").write_text(json.dumps({"pick": pick, "script": script, "render": {
                k: v for k, v in res.items() if k not in ("file", "thumb", "thumb_small")}}, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            failed += 1
            print(traceback.format_exc()[-1800:], flush=True)
    (out / "log.json").write_text(json.dumps(util._events, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(1 if failed == len(wanted) else 0)


if __name__ == "__main__":
    run(sys.argv[1:] or ["evergreen", "trend"])
