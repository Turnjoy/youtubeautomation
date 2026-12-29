"""Local Awakening video pipeline. Requires GEMINI_API_KEY in .env."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ORIGIN_TITLES = {"1a": "Humanity Once Lived Free", "1b": "Before Money, Debt, and Coerced Work"}
BEATS = ["Religion", "Economics", "Politics", "Debt", "Awakening"]
RESERVE = ["How Institutions Shape the Stories We Inherit", "The Price of Belonging: Community, Status, and Consumption", "When Money Becomes a Measure of Human Worth"]
BANNED = re.compile(r"\b(delve|unleash|unlock|tapestry|landscape|testament|realm|beacon|pivotal|crucial)\b", re.I)
_last_gemini_call = 0.0


def load_env():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"\''))


def read_state():
    bible = (ROOT / "book_bible.txt").read_text(encoding="utf-8")
    history = json.loads((ROOT / "history.json").read_text(encoding="utf-8"))
    return bible, history


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def gemini(prompt, model="gemini-2.5-flash-lite", max_tokens=4096, json_mode=True):
    global _last_gemini_call
    # Re-read both canon and state immediately before every API call.
    bible, history = read_state()
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("Set GEMINI_API_KEY in the local .env file")
    body = {"system_instruction": {"parts": [{"text": "Follow this channel doctrine exactly. Return only the requested format.\n\nBOOK BIBLE:\n" + bible + "\n\nHISTORY JSON:\n" + json.dumps(history, ensure_ascii=False)}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.72, "maxOutputTokens": max_tokens}}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={urllib.parse.quote(key)}"
    gap = 15 - (time.monotonic() - _last_gemini_call)
    if _last_gemini_call and gap > 0:
        time.sleep(gap)
    last_error = None
    for attempt in range(6):
        if attempt:
            time.sleep(min(15 * (2 ** (attempt - 1)), 120))
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=180) as response:
                data = json.loads(response.read())
            _last_gemini_call = time.monotonic()
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except urllib.error.HTTPError as exc:
            _last_gemini_call = time.monotonic()
            details = exc.read().decode(errors="replace")
            last_error = RuntimeError(f"Gemini HTTP {exc.code}: {details[:500]}")
            if exc.code not in (429, 500, 502, 503, 504):
                raise last_error from exc
        except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
            _last_gemini_call = time.monotonic()
            last_error = exc
    raise RuntimeError(f"Gemini retries exhausted: {last_error}")


def parse_json(text):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    return json.loads(text)


def topic_queue():
    lines = [x.strip() for x in (ROOT / "topics.txt").read_text(encoding="utf-8").splitlines() if x.strip() and not x.lstrip().startswith("#")]
    return lines


def propose(history):
    existing = topic_queue()
    proposed_path = ROOT / "proposed_topics.txt"
    prior = [x.strip() for x in proposed_path.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    _, history_now = read_state()
    covered = existing + prior + [str(e.get("topic", "")) for e in history_now.get("episodes", [])]
    seen = {x.casefold() for x in covered}
    fresh = []
    for attempt in range(2):
        prompt = "Suggest exactly 5 distinct evergreen documentary topics for Awakening. Avoid every covered topic. Return JSON object {\"topics\":[string,...]}. Covered: " + json.dumps(covered + fresh, ensure_ascii=False)
        result = parse_json(gemini(prompt, max_tokens=1200))
        candidates = [x.strip() for x in result.get("topics", []) if isinstance(x, str) and x.strip()]
        fresh = [x for x in candidates if x.casefold() not in seen]
        if fresh:
            break
    if not fresh:
        fresh = [x for x in RESERVE if x.casefold() not in seen]
    proposed_path.write_text("# Topic Proposer output; newest candidates first.\n" + "\n".join(fresh) + "\n", encoding="utf-8")
    if not history.get("manual_override_queued", False):
        with (ROOT / "topics.txt").open("a", encoding="utf-8") as f:
            for item in fresh:
                if item.casefold() not in {x.casefold() for x in existing}:
                    f.write(item + "\n")
    history["next_topic_suggestion"] = fresh[0] if fresh else None
    (ROOT / "history.json").write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return fresh


def build_script(episode, topic, title, next_title):
    is_origin = episode in ("1a", "1b")
    structure = ("Use 5 to 7 segmented acts, 1900-2250 words, no Awakening section. Each act has title and narration." if is_origin else
                 "Use the five beats in this exact order: Religion, Economics, Politics, Debt, Awakening. 1100-1500 words total, 12-18 scenes.")
    opening = "The first spoken words must calmly state belief in God, distinguish living faith/conscience from man-made institutional control, and say ‘we are here to free the mind.’"
    prompt = f"Create a complete documentary package as JSON with keys title, description, tags (array), acts (array of {{title, beat, narration}}), scenes (array of {{narration, image_prompt}}), book_chapter_md. Episode {episode}; topic {topic}; title {title}. {structure} {opening} For 1A explore life before borders and rulers. For 1B continue directly into life before money, debt and coerced work, then close with a concise spoken teaser/CTA for {next_title!r}. Only 1B gets that teaser. Image prompts: symbolic dark/amber scenes, no text. book_chapter_md is clean prose, no CTA, no stage cues, no Awakening in origin chapter. For standard episodes make book_chapter_md contain five H2 sections exactly named ‘## {topic}: Religion’ through Awakening, with expanded prose."
    return parse_json(gemini(prompt, model="gemini-2.5-flash", max_tokens=10000))


def critique(draft):
    return gemini("Return only concise critique notes: weak hooks, clichés, shallow institutional analysis, preachy tone, and vague Awakening exit. Do not rewrite.\n" + json.dumps(draft, ensure_ascii=False), model="gemini-2.5-flash-lite", max_tokens=1600, json_mode=False)


def edit_script(draft, notes, episode):
    out = parse_json(gemini("Rewrite the package JSON using these critique notes. Preserve schema and factual care. Remove banned words wherever natural. For origin episodes do not add Awakening.\nNOTES:\n" + notes + "\nDRAFT:\n" + json.dumps(draft, ensure_ascii=False), model="gemini-2.5-flash", max_tokens=10000))
    out["acts"] = [{**a, "narration": BANNED.sub("", a.get("narration", ""))} for a in out.get("acts", [])]
    return out


def final_edit(package, episode):
    result = parse_json(gemini("Perform final verification and light corrections. Return locked JSON only with same schema. Ensure exact required God-first opening, natural spoken rhythm, all five ordered beats for standard episodes, no Awakening for 1a/1b, and no banned AI words. For 1B retain a teaser/CTA for next_chapter_title.\n" + json.dumps(package, ensure_ascii=False), model="gemini-2.5-flash-lite", max_tokens=10000))
    narration = " ".join(a.get("narration", "") for a in result.get("acts", []))
    if not all(x in narration[:900].casefold() for x in ("god", "conscience", "free the mind")):
        raise RuntimeError("Final verification failed: required opening phrases missing")
    chapter_opening = result.get("book_chapter_md", "").casefold()[:1200]
    if not all(x in chapter_opening for x in ("god", "conscience", "free the mind")):
        raise RuntimeError("Final verification failed: book chapter is missing its required opening")
    if episode not in ("1a", "1b"):
        text = " ".join(str(a.get("beat", "")) + " " + a.get("narration", "") for a in result.get("acts", [])).casefold()
        positions = [text.find(b.casefold()) for b in BEATS]
        if any(p < 0 for p in positions) or positions != sorted(positions):
            raise RuntimeError("Final verification failed: the five required beats must appear in order")
    if episode in ("1a", "1b") and "awakening" in json.dumps(result.get("book_chapter_md", "")).casefold():
        raise RuntimeError("Origin chapter must not have an Awakening section")
    return result


def image_url(prompt, seed):
    encoded = urllib.parse.quote(prompt + ", dark and amber symbolic cinematic illustration, no text, no letters, no logo, no watermark", safe="")
    return f"https://image.pollinations.ai/prompt/{encoded}?width=1280&height=720&seed={seed}&nologo=true&model=flux"


def download(url, path):
    req = urllib.request.Request(url, headers={"User-Agent": "AwakeningStudio/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        path.write_bytes(r.read())


def produce_media(package, slug):
    outdir = ROOT / "output" / slug
    outdir.mkdir(parents=True, exist_ok=True)
    scenes = package.get("scenes") or [{"narration": a.get("narration", ""), "image_prompt": "A symbolic amber light in darkness"} for a in package.get("acts", [])]
    clips = []
    voice = os.getenv("EDGE_TTS_VOICE", "en-US-AndrewNeural")
    for i, scene in enumerate(scenes, 1):
        text = scene.get("narration", "").strip()
        if not text:
            continue
        audio, image = outdir / f"scene_{i:02d}.mp3", outdir / f"scene_{i:02d}.jpg"
        subprocess.run([sys.executable, "-m", "edge_tts", "--voice", voice, "--text", text, "--write-media", str(audio)], check=True)
        try:
            download(image_url(scene.get("image_prompt", "symbolic dark amber documentary scene"), i), image)
        except Exception as exc:
            print(f"Visual download failed for scene {i}: {exc}; using generated color background")
            image = None
        duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio)], text=True).strip())
        clip = outdir / f"clip_{i:02d}.mp4"
        if image:
            cmd = ["ffmpeg", "-y", "-loop", "1", "-i", str(image), "-i", str(audio), "-t", str(duration), "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,zoompan=z='min(zoom+0.0004,1.08)':d=1:s=1280x720:fps=25,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-shortest", str(clip)]
        else:
            cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x17120e:s=1280x720:r=25", "-i", str(audio), "-t", str(duration), "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-shortest", str(clip)]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip)
    concat = outdir / "concat.txt"
    concat.write_text("\n".join("file '" + p.name.replace("'", "'\\''") + "'" for p in clips), encoding="utf-8")
    final = ROOT / "output" / f"{slug}.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", str(final)], check=True)
    return final


def main():
    load_env()
    parser = argparse.ArgumentParser()
    parser.add_argument("--episode", required=True, help="1a, 1b, or episode number (2+)")
    parser.add_argument("--topic")
    parser.add_argument("--batch", type=int, default=1)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--propose-topics", action="store_true")
    parser.add_argument("--upload", action="store_true")
    args = parser.parse_args()
    _, history = read_state()
    if args.propose_topics:
        print("Suggested topics:", propose(history))
        if not args.topic and not topic_queue():
            return
    if args.batch < 1:
        raise SystemExit("--batch must be at least 1")
    last = history.get("last_generated_at")
    if not args.force and last:
        elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds()
        if elapsed < 7 * 86400:
            raise SystemExit("Weekly cooldown is active. Use --force to bypass it.")
    episode = args.episode.lower()
    for index in range(args.batch):
        _, history = read_state()
        topic = args.topic or (ORIGIN_TITLES.get(episode) if episode in ORIGIN_TITLES else (topic_queue()[0] if topic_queue() else None))
        if not topic:
            print("No queued topic. Proposing evergreen topics now.")
            time.sleep(15)
            propose(history)
            topic = topic_queue()[0]
        title = ORIGIN_TITLES.get(episode, topic)
        slug = f"episode_{episode}_{slugify(title)}"
        logdir = ROOT / "logs" / slug
        logdir.mkdir(parents=True, exist_ok=True)
        next_title = history.get("next_chapter_title", "The Next Chapter")
        draft = build_script(episode, topic, title, next_title)
        (logdir / "draft.json").write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")
        notes = critique(draft)
        (logdir / "critique.txt").write_text(notes, encoding="utf-8")
        edited = edit_script(draft, notes, episode)
        (logdir / "edited.json").write_text(json.dumps(edited, indent=2, ensure_ascii=False), encoding="utf-8")
        final = final_edit(edited, episode)
        (logdir / "final.json").write_text(json.dumps(final, indent=2, ensure_ascii=False), encoding="utf-8")
        chapter_dir = ROOT / "book_chapters" / ("00_origin" if episode in ("1a", "1b") else "01_episodes")
        chapter_dir.mkdir(parents=True, exist_ok=True)
        chapter_path = chapter_dir / f"{slug}.md"
        chapter_path.write_text(f"# {title}\n\n" + final.get("book_chapter_md", "") + "\n", encoding="utf-8")
        video = produce_media(final, slug)
        item = {"episode": episode, "topic": topic, "title": title, "slug": slug, "video": str(video.relative_to(ROOT)), "generated_at": datetime.now(timezone.utc).isoformat()}
        history.setdefault("episodes", []).append(item)
        history["last_generated_at"] = item["generated_at"]
        history["next_chapter_title"] = final.get("next_chapter_title", next_title)
        (ROOT / "history.json").write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if args.upload:
            from pipeline.upload_youtube import upload
            video_id = upload(video, final["title"], final.get("description", ""), final.get("tags"), privacy="unlisted")
            item["youtube_id"] = video_id
        print(f"Created {video}")
        if index + 1 < args.batch:
            time.sleep(15)
    # Unattended topic handoff; append proposal only when no manual queue override exists.
    time.sleep(15)
    _, history = read_state()
    print("Next topic suggestion:", propose(history)[0])


if __name__ == "__main__":
    main()
