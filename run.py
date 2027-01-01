"""Local Awakening video pipeline. Requires GEMINI_API_KEY in .env."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from pipeline.lessons import load_active_lessons, system_prompt_with_lessons

ROOT = Path(__file__).resolve().parent
ORIGIN_TITLES = {"1a": "Humanity Once Lived Free", "1b": "Before Money, Debt, and Coerced Work"}
BEATS = ["Religion", "Economics", "Politics", "Debt", "Awakening"]
RESERVE = ["How Institutions Shape the Stories We Inherit", "The Price of Belonging: Community, Status, and Consumption", "When Money Becomes a Measure of Human Worth"]
BANNED = re.compile(r"\b(delve|unleash|unlock|tapestry|landscape|testament|realm|beacon|pivotal|crucial)\b", re.I)
PRIMARY_GEMINI_MODEL = "gemini-4-hydrogen"
GEMINI_FALLBACK_MODELS = (
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
)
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


def gemini(prompt, model=PRIMARY_GEMINI_MODEL, max_tokens=4096, json_mode=True):
    global _last_gemini_call
    # Re-read both canon and state immediately before every API call.
    bible, history = read_state()
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("Set GEMINI_API_KEY in the local .env file")
    system_instruction = "Follow this channel doctrine exactly. Return only the requested format.\n\nBOOK BIBLE:\n" + bible + "\n\nHISTORY JSON:\n" + json.dumps(history, ensure_ascii=False)
    body = {"system_instruction": {"parts": [{"text": system_prompt_with_lessons(system_instruction)}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.72, "maxOutputTokens": max_tokens}}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    models = (model, *(candidate for candidate in GEMINI_FALLBACK_MODELS if candidate != model))
    failures = []
    for candidate in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent?key={urllib.parse.quote(key)}"
        for attempt in range(3):
            gap = 15 - (time.monotonic() - _last_gemini_call)
            if _last_gemini_call and gap > 0:
                time.sleep(gap)
            if attempt:
                time.sleep(15 * (2 ** (attempt - 1)))
            try:
                req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=180) as response:
                    data = json.loads(response.read())
                _last_gemini_call = time.monotonic()
                return data["candidates"][0]["content"]["parts"][0]["text"]
            except urllib.error.HTTPError as exc:
                _last_gemini_call = time.monotonic()
                try:
                    details = exc.read().decode(errors="replace")
                finally:
                    exc.close()
                failure = f"{candidate} HTTP {exc.code}: {details[:300]}"
                if exc.code in (403, 404, 429):
                    failures.append(failure)
                    print(f"Gemini model {candidate} unavailable (HTTP {exc.code}); trying the next free-tier model.")
                    break
                if exc.code in (500, 502, 503, 504):
                    if attempt < 2:
                        continue
                    failures.append(failure)
                    print(f"Gemini model {candidate} failed after retries; trying the next free-tier model.")
                    break
                raise RuntimeError(f"Gemini request failed: {failure}") from exc
            except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
                _last_gemini_call = time.monotonic()
                if attempt < 2:
                    continue
                failures.append(f"{candidate}: {exc}")
                print(f"Gemini model {candidate} failed after retries; trying the next free-tier model.")
                break
    raise RuntimeError("Gemini free-tier fallback chain exhausted: " + " | ".join(failures))


def parse_json(text):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    return json.loads(text)


def gemini_json(prompt, model=PRIMARY_GEMINI_MODEL, max_tokens=4096):
    retry_prompt = prompt
    for attempt in range(2):
        response = gemini(retry_prompt, model=model, max_tokens=max_tokens, json_mode=True)
        try:
            return parse_json(response)
        except json.JSONDecodeError as exc:
            if attempt:
                raise RuntimeError(f"Gemini returned invalid JSON after one retry: {exc}") from exc
            retry_prompt = (
                f"{prompt}\n\nYour previous response was not valid JSON ({exc.msg}). "
                "Return one complete JSON value only, with properly escaped strings and no Markdown fences. "
                "Do not truncate; close every string, array, and object."
            )
    raise AssertionError("Gemini JSON retry loop exited unexpectedly")


def topic_queue():
    lines = [x.strip() for x in (ROOT / "topics.txt").read_text(encoding="utf-8").splitlines() if x.strip() and not x.lstrip().startswith("#")]
    return lines


def _propose(history):
    existing = topic_queue()
    proposed_path = ROOT / "proposed_topics.txt"
    prior = [x.strip() for x in proposed_path.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    _, history_now = read_state()
    covered = existing + prior + [str(e.get("topic", "")) for e in history_now.get("episodes", [])]
    seen = {x.casefold() for x in covered}
    fresh = []
    for attempt in range(2):
        prompt = "Suggest exactly 5 distinct evergreen documentary topics for Awakening. Avoid every covered topic. Return JSON object {\"topics\":[string,...]}. Covered: " + json.dumps(covered + fresh, ensure_ascii=False)
        result = gemini_json(prompt, max_tokens=1200)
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


def propose(history):
    return _propose(history)


def build_script(episode, topic, title, next_title):
    is_origin = episode in ("1a", "1b")
    structure = ("Use 5 to 7 segmented acts, 1900-2250 words, no Awakening section. Each act has title and narration." if is_origin else
                 "Use the five beats in this exact order: Religion, Economics, Politics, Debt, Awakening. 1100-1500 words total, 12-18 scenes.")
    opening = "The first spoken words must calmly state belief in God, distinguish living faith/conscience from man-made institutional control, and say ‘we are here to free the mind.’"
    prompt = f"Create a complete documentary package as JSON with keys title, description, tags (array), acts (array of {{title, beat, narration}}), scenes (array of {{narration, image_prompt}}), book_chapter_md. Episode {episode}; topic {topic}; title {title}. {structure} {opening} For 1A explore life before borders and rulers. For 1B continue directly into life before money, debt and coerced work, then close with a concise spoken teaser/CTA for {next_title!r}. Only 1B gets that teaser. Image prompts: symbolic dark/amber scenes, no text. book_chapter_md is clean prose, no CTA, no stage cues, no Awakening in origin chapter. For standard episodes make book_chapter_md contain five H2 sections exactly named ‘## {topic}: Religion’ through Awakening, with expanded prose."
    return gemini_json(prompt, max_tokens=10000)


def critique(draft):
    return gemini("Return only concise critique notes: weak hooks, clichés, shallow institutional analysis, preachy tone, and vague Awakening exit. Do not rewrite.\n" + json.dumps(draft, ensure_ascii=False), max_tokens=1600, json_mode=False)


def edit_script(draft, notes, episode):
    out = gemini_json("Rewrite the package JSON using these critique notes. Preserve schema and factual care. Remove banned words wherever natural. For origin episodes do not add Awakening.\nNOTES:\n" + notes + "\nDRAFT:\n" + json.dumps(draft, ensure_ascii=False), max_tokens=10000)
    out["acts"] = [{**a, "narration": BANNED.sub("", a.get("narration", ""))} for a in out.get("acts", [])]
    return out


def final_edit(package, episode):
    result = gemini_json("Perform final verification and light corrections. Return locked JSON only with same schema. Ensure exact required God-first opening, natural spoken rhythm, all five ordered beats for standard episodes, no Awakening for 1a/1b, and no banned AI words. For 1B retain a teaser/CTA for next_chapter_title.\n" + json.dumps(package, ensure_ascii=False), max_tokens=10000)
    return validate_final_package(result, episode)


def validate_final_package(result, episode):
    if not isinstance(result, dict):
        raise RuntimeError("Final verification failed: script package must be a JSON object")
    if not isinstance(result.get("acts"), list) or not result["acts"]:
        raise RuntimeError("Final verification failed: script package has no acts")
    if any(not isinstance(act, dict) for act in result["acts"]):
        raise RuntimeError("Final verification failed: script package contains an invalid act")
    if any(not isinstance(act.get("narration"), str) for act in result["acts"]):
        raise RuntimeError("Final verification failed: an act is missing narration")
    narration = " ".join(str(a.get("narration", "")) for a in result["acts"])
    if not all(x in narration[:900].casefold() for x in ("god", "conscience", "free the mind")):
        raise RuntimeError("Final verification failed: required opening phrases missing")
    chapter = result.get("book_chapter_md")
    if not isinstance(chapter, str):
        raise RuntimeError("Final verification failed: book chapter must be text")
    chapter_opening = chapter.casefold()[:1200]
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


def _redact_download_url(url):
    parsed = urllib.parse.urlsplit(url)
    hostname = parsed.hostname or "[REDACTED]"
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    if parsed.port:
        hostname = f"{hostname}:{parsed.port}"
    secret_names = {
        "key", "apikey", "accesskey", "token", "accesstoken", "refreshtoken",
        "secret", "clientsecret", "password", "auth", "authorization",
        "signature", "sig", "credential", "credentials",
    }
    query = []
    for name, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
        normalized = re.sub(r"[^a-z0-9]", "", name.casefold())
        if normalized in secret_names or normalized.endswith(
            ("apikey", "accesstoken", "refreshtoken", "clientsecret", "password", "signature", "credential")
        ):
            value = "[REDACTED]"
        query.append((name, value))
    return urllib.parse.urlunsplit(
        (parsed.scheme, hostname, parsed.path, urllib.parse.urlencode(query), "")
    )


def _redact_download_diagnostic(value):
    from pipeline.reporter import redact_sensitive

    text = redact_sensitive(str(value))
    text = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/-]+=*", r"\1[REDACTED]", text)
    text = re.sub(
        r"(?i)([\"']?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|token|password|authorization|signature|credential)[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}&]+",
        r"\1[REDACTED]",
        text,
    )
    return re.sub(
        r"https?://[^\s\"'<>]+",
        lambda match: _redact_download_url(match.group(0)),
        text,
    )


def _generate_fallback_image(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x17120e:s=1280x720",
            "-frames:v", "1", str(path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return path


def download(url, path):
    req = urllib.request.Request(url, headers={"User-Agent": "AwakeningStudio/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            path = Path(path)
            path.write_bytes(response.read())
            return path
    except urllib.error.HTTPError as error:
        try:
            body = error.read().decode("utf-8", errors="replace")
        finally:
            error.close()
        safe_url = _redact_download_url(url)
        safe_body = _redact_download_diagnostic(body)[:1500] or "<empty response body>"
        print(f"Image download HTTP {error.code} for {safe_url}; response: {safe_body}")
        if error.code in {402, 403, 429}:
            print(f"Using a local generated fallback frame for HTTP {error.code}.")
            return _generate_fallback_image(path)
        raise RuntimeError(
            f"Image download failed with HTTP {error.code} for {safe_url}; response: {safe_body}"
        ) from None


def synthesize_voice(text, audio_path, voice):
    audio_path = Path(audio_path)
    fallback_audio = audio_path.with_suffix(".wav")
    fallback_marker = audio_path.parent / ".edge_tts_unavailable"
    if not fallback_marker.exists():
        try:
            subprocess.run([sys.executable, "-m", "edge_tts", "--voice", voice, "--text", text,
                            "--write-media", str(audio_path)], check=True)
            return audio_path
        except subprocess.CalledProcessError:
            fallback_marker.write_text("Edge TTS unavailable; using espeak-ng fallback.\n", encoding="utf-8")
            print("Edge TTS is unavailable on this runner; switching this episode to espeak-ng.")
    fallback = shutil.which("espeak-ng") or shutil.which("espeak")
    if not fallback:
        raise RuntimeError("Edge TTS is unavailable and neither espeak-ng nor espeak is installed")
    subprocess.run([fallback, "-v", "en-us", "-s", "150", "-w", str(fallback_audio), text], check=True)
    return fallback_audio


def produce_media(package, slug, topic):
    from pipeline.reporter import run_reported
    outdir = ROOT / "output" / slug
    outdir.mkdir(parents=True, exist_ok=True)
    scenes = package.get("scenes") or [{"narration": a.get("narration", ""), "image_prompt": "A symbolic amber light in darkness"} for a in package.get("acts", [])]
    clips = []
    voice = os.getenv("EDGE_TTS_VOICE", "en-US-AndrewNeural")
    for i, scene in enumerate(scenes, 1):
        text = scene.get("narration", "").strip()
        if not text:
            continue
        audio_mp3, audio_wav, image = outdir / f"scene_{i:02d}.mp3", outdir / f"scene_{i:02d}.wav", outdir / f"scene_{i:02d}.jpg"
        if audio_mp3.is_file() and audio_mp3.stat().st_size > 0:
            audio = audio_mp3
        elif audio_wav.is_file() and audio_wav.stat().st_size > 0:
            audio = audio_wav
        else:
            audio = run_reported("Voice Producer", "youtube", topic, synthesize_voice, text, audio_mp3, voice)
        try:
            if not image.is_file() or image.stat().st_size == 0:
                run_reported("Visual Producer", "youtube", topic, download,
                             image_url(scene.get("image_prompt", "symbolic dark amber documentary scene"), i), image)
        except Exception as exc:
            print(f"Visual download failed for scene {i}: {exc}; using generated color background")
            image = None
        duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio)], text=True).strip())
        clip = outdir / f"clip_{i:02d}.mp4"
        if clip.is_file() and clip.stat().st_size > 0:
            clips.append(clip)
            continue
        if image:
            cmd = ["ffmpeg", "-y", "-loop", "1", "-i", str(image), "-i", str(audio), "-t", str(duration), "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,zoompan=z='min(zoom+0.0004,1.08)':d=1:s=1280x720:fps=25,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-shortest", str(clip)]
        else:
            cmd = ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x17120e:s=1280x720:r=25", "-i", str(audio), "-t", str(duration), "-vf", "format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-shortest", str(clip)]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip)
    concat = outdir / "concat.txt"
    concat.write_text("\n".join("file '" + p.name.replace("'", "'\\''") + "'" for p in clips), encoding="utf-8")
    final = ROOT / "output" / f"{slug}.mp4"
    if not final.is_file() or final.stat().st_size == 0:
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", str(final)], check=True)
    return final


def _artifact_role(state, role, stage, topic, path, operation, decode, *args, fallback=None, **kwargs):
    from pipeline.relay_state import RelayRoleFailed, run_role, save_state
    from pipeline.reporter import report_status
    path = Path(path)
    if role in state["completed_roles"] and path.is_file():
        return _decode_artifact(path, decode)
    if role in state["completed_roles"]:
        state["completed_roles"].remove(role)

    def build_and_save():
        value = operation(*args, **kwargs)
        path.parent.mkdir(parents=True, exist_ok=True)
        if decode is json.loads:
            path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            path.write_text(str(value), encoding="utf-8")
        return value

    try:
        return run_role(state, role, stage, topic, build_and_save)
    except RelayRoleFailed:
        if fallback is None:
            raise
        value = fallback()
        path.parent.mkdir(parents=True, exist_ok=True)
        if decode is json.loads:
            path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            path.write_text(str(value), encoding="utf-8")
        state["completed_roles"].append(role)
        state.setdefault("fallback_roles", [])
        if role not in state["fallback_roles"]:
            state["fallback_roles"].append(role)
        state["current_role"] = ""
        state["failed_role"] = ""
        state["last_error"] = ""
        save_state(state)
        report_status(role, stage, topic, "passed", "Used previous-stage fallback output")
        print(f"{role} unavailable; passed its previous valid input to the next role.")
        return value


def _read_text(path):
    return Path(path).read_text(encoding="utf-8")


def _decode_artifact(path, decode):
    path = Path(path)
    if decode is json.loads:
        return decode(path.read_text(encoding="utf-8"))
    return decode(path)


def _collect_ready_video(video_path, destination):
    source = Path(video_path)
    target = Path(destination)
    if not source.is_file() or source.stat().st_size == 0:
        raise RuntimeError("The assembled video is missing or empty.")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _consume_topic(topic):
    path = ROOT / "topics.txt"
    lines = path.read_text(encoding="utf-8").splitlines()
    removed = False
    kept = []
    for line in lines:
        if not removed and line.strip().casefold() == topic.strip().casefold():
            removed = True
            continue
        kept.append(line)
    if removed:
        path.write_text("\n".join(kept).rstrip() + "\n", encoding="utf-8")


def _process_episode(args, state, topic):
    from pipeline.relay_state import RelayRoleFailed, run_role, save_state, start_topic
    from pipeline.reporter import report_status
    episode = args.episode.lower()
    start_topic(state, topic, "youtube")
    if state.get("next_topic_override") == topic:
        state["next_topic_override"] = ""
        save_state(state)
    title = ORIGIN_TITLES.get(episode, topic)
    slug = f"episode_{episode}_{slugify(title)}"
    requested_role = state.pop("requested_role", "")
    if requested_role in {"Voice Producer", "Visual Producer"}:
        media_dir = ROOT / "output" / slug
        patterns = ("scene_*.mp3", "scene_*.wav", "scene_*.jpg", "clip_*.mp4")
        selected_patterns = ("scene_*.mp3", "scene_*.wav") if requested_role == "Voice Producer" else ("scene_*.jpg",)
        for pattern in selected_patterns + ("clip_*.mp4",):
            for artifact in media_dir.glob(pattern):
                artifact.unlink(missing_ok=True)
        (ROOT / "output" / f"{slug}.mp4").unlink(missing_ok=True)
        save_state(state)
    logdir = ROOT / "logs" / slug
    logdir.mkdir(parents=True, exist_ok=True)
    _, history = read_state()
    next_title = history.get("next_chapter_title", "The Next Chapter")
    draft = _artifact_role(state, "Documentary Scriptwriter", "youtube", topic, logdir / "draft.json",
                           build_script, json.loads, episode, topic, title, next_title)
    notes = _artifact_role(
        state, "Script Critic", "youtube", topic, logdir / "critique.txt",
        critique, _read_text, draft,
        fallback=lambda: "Critique unavailable; preserve the complete draft and continue.",
    )
    edited = _artifact_role(state, "Script Editor", "youtube", topic, logdir / "edited.json",
                            edit_script, json.loads, draft, notes, episode,
                            fallback=lambda: draft)
    final = _artifact_role(state, "Final Script Reviewer", "youtube", topic, logdir / "final.json",
                           final_edit, json.loads, edited, episode,
                           fallback=lambda: validate_final_package(edited, episode))
    chapter_dir = ROOT / "book_chapters" / ("00_origin" if episode in ("1a", "1b") else "01_episodes")
    chapter_path = chapter_dir / f"{slug}.md"
    if "Book Chapter Writer" not in state["completed_roles"]:
        def write_chapter():
            chapter_dir.mkdir(parents=True, exist_ok=True)
            chapter_path.write_text(f"# {title}\n\n" + final.get("book_chapter_md", "") + "\n", encoding="utf-8")
        try:
            run_role(state, "Book Chapter Writer", "book", topic, write_chapter)
        except RelayRoleFailed:
            print("Book Chapter Writer failed; continuing with the independent video and upload path.")
    video_path = ROOT / "output" / f"{slug}.mp4"
    if requested_role == "Video Assembler":
        video_path.unlink(missing_ok=True)
    if "Video Assembler" in state["completed_roles"] and video_path.is_file():
        video = video_path
    else:
        if "Video Assembler" in state["completed_roles"]:
            state["completed_roles"].remove("Video Assembler")
        video = run_role(state, "Video Assembler", "youtube", topic, produce_media, final, slug, topic)
    ready_video = ROOT / "output" / "ready-video.mp4"
    if "Video Ready Collector" in state["completed_roles"] and not ready_video.is_file():
        state["completed_roles"].remove("Video Ready Collector")
    run_role(state, "Video Ready Collector", "youtube", topic, _collect_ready_video, video, ready_video)
    item = next((entry for entry in history.get("episodes", []) if entry.get("slug") == slug), None)
    if item is None:
        item = {"episode": episode, "topic": topic, "title": title, "slug": slug,
                "video": str(video.relative_to(ROOT)), "generated_at": datetime.now(timezone.utc).isoformat()}
        history.setdefault("episodes", []).append(item)
    if args.upload:
        if not video.is_file() or video.stat().st_size == 0:
            raise RuntimeError("YouTube upload blocked: assembled video is missing or empty")
        if "YouTube Uploader" not in state["completed_roles"] or not item.get("youtube_id"):
            from pipeline.upload_youtube import upload
            def upload_and_save():
                video_id = upload(video, final["title"], final.get("description", ""), final.get("tags"), privacy="unlisted")
                item["youtube_id"] = video_id
                (ROOT / "history.json").write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                return video_id
            run_role(state, "YouTube Uploader", "youtube", topic, upload_and_save)
    history["last_generated_at"] = item["generated_at"]
    history["next_chapter_title"] = final.get("next_chapter_title", next_title)
    (ROOT / "history.json").write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if "__episode_published__" not in state["completed_roles"]:
        state["completed_roles"].append("__episode_published__")
        state["package_status"] = "published" if item.get("youtube_id") else "ready"
        state["episodes_completed_this_week"] = int(state.get("episodes_completed_this_week", 0)) + 1
        state["last_completed_topic"] = topic
        _consume_topic(topic)
        state["active_topic"] = ""
        state["current_role"] = ""
        state["failed_role"] = ""
        state["last_error"] = ""
        state["completed_roles"] = []
        save_state(state)
    report_status("Episode Package", "youtube", topic, "passed", f"Package {state.get('package_status', 'ready')}")
    print(f"Created {video}")


def main():
    load_env()
    parser = argparse.ArgumentParser()
    parser.add_argument("--episode", default="2", help="1a, 1b, or episode number (2+); defaults to 2 for the daily relay")
    parser.add_argument("--topic")
    parser.add_argument("--batch", type=int, default=1)
    parser.add_argument("--force", action="store_true", help="Retained for compatibility; daily relay no longer uses a weekly cooldown")
    parser.add_argument("--propose-topics", action="store_true")
    parser.add_argument("--upload", action="store_true")
    args = parser.parse_args()
    if args.batch < 1:
        raise SystemExit("--batch must be at least 1")
    load_active_lessons()
    from pipeline.relay_state import RelayRoleFailed, load_state, run_role, save_state, start_topic, sync_controls, wait_if_paused
    state = load_state()
    sync_controls(state)
    try:
        wait_if_paused(state)
        _, history = read_state()
        if args.propose_topics:
            start_topic(state, "topic proposal", "utility")
            path = ROOT / "proposed_topics.txt"
            proposed = run_role(state, "Topic Proposer", "utility", "topic proposal", propose, history,
                                skip_value=[line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")] if path.is_file() else [])
            print("Suggested topics:", proposed)
            return
        episode = args.episode.lower()
        for _ in range(args.batch):
            sync_controls(state)
            active = state.get("active_topic") if state.get("workflow") == "youtube" else ""
            if args.topic:
                topic = args.topic
            elif active and state.get("failed_role"):
                topic = active
            elif state.get("next_topic_override"):
                topic = state["next_topic_override"]
            elif active and "__episode_published__" not in state.get("completed_roles", []):
                topic = active
            else:
                topic = ORIGIN_TITLES.get(episode) or (topic_queue()[0] if topic_queue() else "")
            if not topic:
                start_topic(state, "topic proposal", "utility")
                proposed = run_role(state, "Topic Proposer", "utility", "topic proposal", propose, history, skip_value=[])
                topic = proposed[0] if proposed else (topic_queue()[0] if topic_queue() else "")
                if not topic:
                    print("No topic is available; relay checkpoint retained.")
                    return
            _process_episode(args, state, topic)
            args.topic = None
    except RelayRoleFailed as error:
        print(str(error))
        print("The relay saved this role and will resume from it on the next daily run.")
        return


if __name__ == "__main__":
    main()
