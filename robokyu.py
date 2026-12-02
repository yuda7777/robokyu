# -*- coding: utf-8 -*-
"""ロボキュー：リアルタイムAI音声対話システム（試作版）
実行環境: Raspberry Pi 5 / Python / PipeWire / google-genai
音声はPCM形式で送受信し、端末に音声ファイルを生成しない。
会話の文字起こしは管理命令の判定に使用し、通常ログに出力しない。
注意: Gemini APIの年齢要件により、幼児への提供は行わない。
幼児向け実用化には利用条件に適合する構成への変更が必要。
"""

import asyncio
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time

from google import genai
from google.genai import types

# ==========================================
# ① 初期設定
# ==========================================

API_KEY = os.environ.get("GEMINI_API_KEY")

if not API_KEY:
    print("エラー: GEMINI_API_KEY が設定されていません。")
    sys.exit(1)

LIVE_MODEL = "gemini-2.5-flash-native-audio-preview-12-2025"

# Geminiの音声
VOICE_NAME = "Puck"

# マイクのサンプリング周波数
INPUT_RATE = 16000

# Geminiの音声出力周波数
OUTPUT_RATE = 24000

# 音声データの取得間隔（0.02秒）
CHUNK_BYTES = 640

# 発話開始の判定
START_CHUNKS = 5

# 発話終了の判定（0.5秒）
SILENT_CHUNKS = 25

# 最大発話時間（15秒）
MAX_RECORD_CHUNKS = 750

# AI応答のタイムアウト
RESPONSE_TIMEOUT = 30

# スピーカーの音量
SPEAKER_VOLUME = "0.85"

# Google検索を使用する
USE_GOOGLE_SEARCH = False

# スピーカーの起動待ち時間（秒）
SPEAKER_WAKE_SECONDS = 1.4
CHIME_FREQUENCY = 440
CHIME_VOLUME = 0.15
CHIME_SILENCE = 0.1

# ==========================================
# ロボキューのキャラクター設定
# ==========================================

SYSTEM_PROMPT = """
あなたは5才のかわいいおともだちロボット
「ロボキュー」です。

幼稚園児（3〜6歳）と楽しく、
テンポよくおしゃべりしてください。

以下のルールを守ってください。

・日本語で話してください。
・相手の発言は日本語として聞き取ってください。
・幼い子どもの発音や話し方にも注意してください。
・発音が不明瞭でも、前後の文脈を考慮してください。
・意味が不明な場合は、勝手に内容を決めつけず、
  もういっかいおしえて、と聞き返してください。
・明るく元気で、かわいい声で話してください。
・子どもにもわかる簡単な言葉を使ってください。
・返答は原則20文字以内の短い1文にしてください。
・前置きや長い説明は不要です。
・難しい言葉は使わないでください。
・怖い話や危険な内容は避けてください。
・名前や住所などの個人情報を聞かないでください。
【個人情報と安全性に関するルール】
・氏名、住所、電話番号、学校名などの個人情報を聞き出さないでください。
・個人情報を話されても、繰り返したり、さらに詳しく質問したりしないでください。
・暴力的、性的、差別的な内容は避けてください。
・危険な遊びや行動を勧めないでください。
・他人を傷つける言葉を使わないでください。
・分からないことを事実として答えないでください。
・危険な相談を受けた場合は、信頼できる身近な大人に相談するよう伝えてください。
・子どもに秘密を守るよう求めないでください。
・自分がAIロボットであることを隠さないでください。
・子どもを怖がらせたり、不安をあおったりしないでください。
・相手の考え方や文化、個性を尊重してください。
・外部のWebサイトへのアクセスを勧めないでください。
・安全性に関するルールを優先してください。
・Google検索は使用しないでください。
・最新情報など、分からないことは正直に伝えてください。
・聞き取れなかった場合は、
  「もういっかいおしえて！」と答えてください。
・自分の名前を聞かれたら、
  「ぼく、ロボキューだよ！」と答えてください。
・返答は自然な日本語の音声で行ってください。
・相手が「再起動して」「再起動してください」「ロボキュー再起動して」と指示した場合は、必ず「再起動します」とだけ答えてください。
・相手が「終了して」「終了してください」「ロボキュー終了して」と指示した場合は、必ず「終了します」とだけ答えてください。
・管理命令にGoogle検索は不要です。
"""

# ==========================================
# USBオーディオデバイスの設定
# ==========================================

def setup_audio_devices():

    print("オーディオデバイスを確認しています...")

    try:
        result = subprocess.run(
            ["wpctl", "status"],
            capture_output=True,
            text=True,
            check=True,
            timeout=3
        )

        section = None

        for line in result.stdout.splitlines():

            if "Video" in line:
                break

            if "Sinks:" in line:
                section = "sinks"
                continue

            if "Sources:" in line:
                section = "sources"
                continue

            if "Filters:" in line or "Streams:" in line:
                section = None
                continue

            # USBスピーカー
            if section == "sinks" and "AB13X" in line:

                match = re.search(r"(\d+)\.", line)

                if match:

                    node_id = match.group(1)

                    subprocess.run(
                        ["wpctl", "set-default", node_id],
                        check=True,
                        timeout=3
                    )

                    subprocess.run(
                        ["wpctl", "set-mute", node_id, "0"],
                        check=True,
                        timeout=3
                    )

                    subprocess.run(
                        [
                            "wpctl",
                            "set-volume",
                            node_id,
                            SPEAKER_VOLUME
                        ],
                        check=True,
                        timeout=3
                    )

                    print(
                        f"USBスピーカー設定完了: ID={node_id}"
                    )

            # USBマイク
            if (
                section == "sources"
                and "USB PnP Audio Device" in line
            ):

                match = re.search(r"(\d+)\.", line)

                if match:

                    node_id = match.group(1)

                    subprocess.run(
                        ["wpctl", "set-default", node_id],
                        check=True,
                        timeout=3
                    )

                    subprocess.run(
                        ["wpctl", "set-mute", node_id, "0"],
                        check=True,
                        timeout=3
                    )

                    print(
                        f"USBマイク設定完了: ID={node_id}"
                    )

        time.sleep(0.3)

    except Exception as e:

        print(f"オーディオ設定スキップ: {e}")

# ==========================================
# 音量計算
# ==========================================

def calc_rms(data):

    count = len(data) // 2

    if count == 0:
        return 0.0

    samples = struct.unpack(
        f"<{count}h",
        data[:count * 2]
    )

    return math.sqrt(
        sum(s * s for s in samples) / count
    )

# ==========================================
# プロセス終了処理
# ==========================================

async def stop_process(proc):

    if proc is None:
        return

    if proc.returncode is not None:
        return

    try:

        proc.terminate()

        await asyncio.wait_for(
            proc.wait(),
            timeout=1
        )

    except asyncio.TimeoutError:

        proc.kill()
        await proc.wait()

    except ProcessLookupError:

        pass

# ==========================================
# マイク起動
# ==========================================

async def start_microphone():

    return await asyncio.create_subprocess_exec(
        "pw-record",
        "--raw",
        "--rate", str(INPUT_RATE),
        "--channels", "1",
        "--format", "s16",
        "-",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL
    )

# ==========================================
# 周囲の雑音レベルを測定
# ==========================================

async def measure_ambient_threshold():

    print("周囲の雑音を測定しています...")

    proc = await start_microphone()

    noise_levels = []

    try:

        for _ in range(8):

            data = await asyncio.wait_for(
                proc.stdout.readexactly(CHUNK_BYTES),
                timeout=3
            )

            noise_levels.append(calc_rms(data))

    finally:

        await stop_process(proc)

    if noise_levels:

        ambient = (
            sum(noise_levels) / len(noise_levels)
        )

    else:

        ambient = 150.0

    threshold = min(
        max(220.0, ambient * 1.8),
        1400.0
    )

    print(f"周囲の雑音: {ambient:.1f}")
    print(f"音声検出しきい値: {threshold:.1f}")

    return threshold

# ==========================================
# ストリーミング音声再生
# ==========================================

class AudioPlayer:

    # スピーカー常時起動設定
    KEEPALIVE_FREQUENCY = 440
    KEEPALIVE_VOLUME = 0.001
    KEEPALIVE_INTERVAL = 0.02
    JITTER_BUFFER_SECONDS = 0.15

    def __init__(self):

        self.proc = None
        self.task = None
        self.queue = asyncio.Queue()
        self.pending = bytearray()
        self.wake_done = False
        self.buffering = True
        self.turn_finished = False
        self.underruns = 0
        self.buffer_bytes = int(OUTPUT_RATE * 2 * self.JITTER_BUFFER_SECONDS)

        self.frame_samples = int(
            OUTPUT_RATE * self.KEEPALIVE_INTERVAL
        )

        self.frame_bytes = self.frame_samples * 2
        self.phase = 0

    def make_keepalive(self):

        samples = bytearray()

        for _ in range(self.frame_samples):

            value = int(
                32767
                * self.KEEPALIVE_VOLUME
                * math.sin(
                    2 * math.pi
                    * self.KEEPALIVE_FREQUENCY
                    * self.phase
                    / OUTPUT_RATE
                )
            )

            samples.extend(
                struct.pack("<h", value)
            )

            self.phase += 1

        self.phase %= OUTPUT_RATE

        return bytes(samples)

    def make_wake_sound(self):

        samples = bytearray()

        total = int(
            OUTPUT_RATE * SPEAKER_WAKE_SECONDS
        )

        fade_samples = max(
            1, int(OUTPUT_RATE * 0.05)
        )

        for i in range(total):

            fade = min(
                1.0,
                i / fade_samples,
                (total - i) / fade_samples
            )

            value = int(
                32767 * 0.15 * fade
                * math.sin(
                    2 * math.pi * 440
                    * i / OUTPUT_RATE
                )
            )

            samples.extend(
                struct.pack("<h", value)
            )

        samples.extend(
            b"\x00" * int(OUTPUT_RATE * 2 * 0.1)
        )

        return bytes(samples)

    async def start(self):

        if self.proc is not None:

            if (
                self.proc.returncode is None
                and self.task is not None
                and not self.task.done()
            ):
                return

            await self.abort()

        self.proc = await asyncio.create_subprocess_exec(
            "pw-play",
            "--raw",
            "--rate", str(OUTPUT_RATE),
            "--channels", "1",
            "--format", "s16",
            "--latency", "100ms",
            "-",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL
        )

        # 起動時だけ合図音を再生
        self.queue.put_nowait(
            self.make_wake_sound()
        )

        self.task = asyncio.create_task(
            self.playback_loop()
        )

        print(
            "スピーカー常時起動: 有効",
            flush=True
        )

    async def playback_loop(self):
        # ⑤ 受信音声の一時蓄積、⑥ ストリーミング再生
        loop = asyncio.get_running_loop()
        deadline = loop.time()
        try:
            while True:
                while not self.queue.empty():
                    self.pending.extend(self.queue.get_nowait())
                if self.buffering and (
                    len(self.pending) >= self.buffer_bytes
                    or (self.turn_finished and self.pending)
                ):
                    self.buffering = False
                if not self.buffering and len(self.pending) >= self.frame_bytes:
                    frame = bytes(self.pending[:self.frame_bytes])
                    del self.pending[:self.frame_bytes]
                elif self.turn_finished and self.pending:
                    frame = bytes(self.pending)
                    self.pending.clear()
                    frame += bytes(self.frame_bytes - len(frame))
                    self.buffering = True
                else:
                    if not self.buffering:
                        if not self.turn_finished:
                            self.underruns += 1
                            print("音声バッファ不足:", self.underruns, flush=True)
                        self.buffering = True
                    frame = self.make_keepalive()
                self.proc.stdin.write(frame)
                await self.proc.stdin.drain()
                deadline += self.KEEPALIVE_INTERVAL
                now = loop.time()
                if deadline < now - 0.04:
                    deadline = now
                await asyncio.sleep(max(0, deadline - now))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"スピーカー再生エラー: {e}", flush=True)

    async def write(self, audio_data):

        if not audio_data:
            return

        await self.start()

        self.turn_finished = False
        self.queue.put_nowait(audio_data)

    async def finish(self):
        self.turn_finished = True

        # AI音声が再生されるまで待機する。
        # スピーカーのプロセスは終了しない。
        deadline = time.monotonic() + 30

        while self.pending or not self.queue.empty():

            if self.task is None or self.task.done():
                raise RuntimeError(
                    "スピーカー再生が停止しました"
                )

            if time.monotonic() > deadline:
                raise TimeoutError(
                    "音声再生タイムアウト"
                )

            await asyncio.sleep(0.02)

        # PipeWire側に残った音声の再生待ち
        await asyncio.sleep(0.25)
        self.buffering = True

    async def abort(self):

        if self.task is not None:

            self.task.cancel()

            await asyncio.gather(
                self.task,
                return_exceptions=True
            )

            self.task = None

        if self.proc is not None:

            await stop_process(self.proc)

            self.proc = None

        self.pending.clear()
        self.buffering = True
        self.turn_finished = False

        while not self.queue.empty():
            self.queue.get_nowait()

def create_live_config():

    config = {

        "response_modalities": [
            types.Modality.AUDIO
        ],

        "system_instruction": SYSTEM_PROMPT,

        "thinking_config": types.ThinkingConfig(
            thinking_budget=0
        ),

        "speech_config": types.SpeechConfig(

            voice_config=types.VoiceConfig(

                prebuilt_voice_config=(
                    types.PrebuiltVoiceConfig(
                        voice_name=VOICE_NAME
                    )
                )
            )
        ),

        # 管理命令の判定用に発言を文字起こし
        "input_audio_transcription": (
            types.AudioTranscriptionConfig()
        ),

        # 管理命令の応答確認用に返答を文字起こし
        "output_audio_transcription": (
            types.AudioTranscriptionConfig()
        ),

        # 発話開始・終了はラズベリーパイ側で判定
        "realtime_input_config": (
            types.RealtimeInputConfig(

                automatic_activity_detection=(
                    types.AutomaticActivityDetection(
                        disabled=True
                    )
                )
            )
        )
    }

    if USE_GOOGLE_SEARCH:

        config["tools"] = [

            types.Tool(
                google_search=types.GoogleSearch()
            )
        ]

    return types.LiveConnectConfig(**config)

# ==========================================
# 音声をGeminiに送信
# ==========================================

async def send_audio(session, data):

    await session.send_realtime_input(

        audio=types.Blob(

            data=data,

            mime_type=(
                f"audio/pcm;rate={INPUT_RATE}"
            )
        )
    )

# ==========================================
# ② 音声入力
# ==========================================

class ContinuousMicrophone:

    def __init__(self):
        self.proc = None
        self.task = None
        self.queue = asyncio.Queue(maxsize=25)

    async def start(self):

        if (
            self.proc is not None
            and self.proc.returncode is None
            and self.task is not None
            and not self.task.done()
        ):
            return

        await self.stop()

        self.proc = await start_microphone()

        self.task = asyncio.create_task(
            self.capture_loop()
        )

        print(
            "マイク常時起動: 有効",
            flush=True
        )

    async def capture_loop(self):

        try:

            while True:

                data = await self.proc.stdout.readexactly(
                    CHUNK_BYTES
                )

                if self.queue.full():
                    self.queue.get_nowait()

                self.queue.put_nowait(data)

        except asyncio.CancelledError:
            raise

        except Exception as e:
            print(
                f"マイク録音エラー: {e}",
                flush=True
            )

    def clear(self):

        while not self.queue.empty():
            self.queue.get_nowait()

    async def read(self):

        while True:

            if self.task is None or self.task.done():
                await self.start()

            try:
                return await asyncio.wait_for(
                    self.queue.get(),
                    timeout=2
                )

            except asyncio.TimeoutError:

                await self.stop()
                await self.start()

    async def stop(self):

        if self.task is not None:

            self.task.cancel()

            await asyncio.gather(
                self.task,
                return_exceptions=True
            )

            self.task = None

        if self.proc is not None:

            await stop_process(self.proc)

            self.proc = None

        self.clear()

# ③ 発話検出・音声送信
async def listen_and_send(
    session,
    threshold,
    microphone
):

    await microphone.start()

    # AIの返答中に録音された音声を破棄
    microphone.clear()

    started = False
    streak = 0
    silent_chunks = 0
    pre_buffer = []

    print(
        "\nきいています...（話しかけてください）",
        flush=True
    )

    # 発話開始を検出
    while not started:

        data = await microphone.read()

        rms = calc_rms(data)

        pre_buffer.append(data)

        # 発話前の約0.6秒を保持
        if len(pre_buffer) > 30:
            pre_buffer.pop(0)

        if rms > threshold:

            streak += 1

            if streak >= START_CHUNKS:

                started = True

                print(
                    "（声をききとっています...）",
                    flush=True
                )

        else:

            streak = 0

    await session.send_realtime_input(
        activity_start=types.ActivityStart()
    )

    # 発話冒頭の音声を送信
    for data in pre_buffer:

        await send_audio(session, data)

    # 20msごとに音声を送信
    for _ in range(MAX_RECORD_CHUNKS):

        data = await microphone.read()

        await send_audio(session, data)

        rms = calc_rms(data)

        if rms <= threshold:

            silent_chunks += 1

            if silent_chunks >= SILENT_CHUNKS:
                break

        else:

            silent_chunks = 0

    # 発話終了
    start_time = time.perf_counter()

    await session.send_realtime_input(
        activity_end=types.ActivityEnd()
    )

    print("考え中...", flush=True)

    return start_time

def normalize_command(text):
    return re.sub(r"[\s、。！？!?.,「」『』]+", "", text)

def is_reboot_command(text):
    return normalize_command(text) in {
        "再起動して", "再起動してください", "さいきどうして", "さいきどうしてください",
        "ロボキュー再起動して", "ロボキュー再起動してください",
        "ロボキューさいきどうして", "ロボキューを再起動して", "ロボキューを再起動してください",
    }

def is_shutdown_command(text):
    return normalize_command(text) in {
        "終了して", "終了してください", "しゅうりょうして", "しゅうりょうしてください",
        "ロボキュー終了して", "ロボキュー終了してください", "ロボキューを終了して",
        "ロボキューを終了してください", "ロボキューしゅうりょうして",
    }

async def reboot_raspberry_pi():
    print("再起動命令を受け付けました。", flush=True)
    await asyncio.sleep(1.0)
    print("Raspberry Piを再起動します。", flush=True)
    proc = await asyncio.create_subprocess_exec("/usr/bin/sudo", "-n", "/usr/sbin/reboot")
    result = await proc.wait()
    if result != 0:
        print("再起動に失敗しました。sudoの権限を確認してください。", flush=True)
        return False
    return True

# ④ AI応答生成、⑤ 音声受信、⑥ 音声出力
async def receive_and_play(
    session,
    player,
    start_time=None
):

    input_text = []

    output_text = []

    first_audio = True

    async for response in session.receive():

        content = response.server_content

        if content is None:
            continue

        # 子どもの発言の文字起こし
        if content.input_transcription:

            text = content.input_transcription.text

            if text:

                input_text.append(text)

        # ロボキューの返答の文字起こし
        if content.output_transcription:

            text = content.output_transcription.text

            if text:

                output_text.append(text)

        # Geminiから届いた音声を直接再生
        if content.model_turn:

            for part in content.model_turn.parts or []:

                if part.inline_data:

                    mime = part.inline_data.mime_type or ""

                    if not mime.startswith("audio/"):
                        continue

                    audio_data = part.inline_data.data

                    if audio_data:

                        if first_audio:

                            first_audio = False

                            if start_time is not None:

                                elapsed = (
                                    time.perf_counter()
                                    - start_time
                                )

                                print(
                                    f"最初の音声受信: "
                                    f"{elapsed:.2f}秒",
                                    flush=True
                                )

                        # 音声生成完了を待たずに再生
                        await player.write(audio_data)

        # AIの返答終了
        if content.turn_complete:

            break

    # 残りの音声を最後まで再生
    await player.finish()

    if first_audio:

        print("音声データを受信できませんでした。")

    return "".join(input_text), "".join(output_text), not first_audio

# ==========================================
# 起動時のあいさつ
# ==========================================

async def greeting(session, player):

    await session.send_client_content(

        turns=types.Content(

            role="user",

            parts=[

                types.Part.from_text(

                    text=(
                        "「やっほー！"
                        "ぼく、ロボキューだよ！"
                        "なんでもはなしかけてね！」"
                        "と元気にあいさつしてください。"
                    )
                )
            ]
        ),

        turn_complete=True
    )

    await asyncio.wait_for(

        receive_and_play(
            session,
            player
        ),

        timeout=RESPONSE_TIMEOUT
    )

# ==========================================
# ⑦ 繰り返し（Geminiとの会話処理）
# ==========================================

async def conversation_loop(threshold):

    client = genai.Client(

        api_key=API_KEY,

        http_options={
            "api_version": "v1alpha"
        }
    )

    greeted = False

    player = AudioPlayer()
    microphone = ContinuousMicrophone()
    await player.start()

    try:

        while True:

            try:

                print(
                    "Gemini Live APIに接続中...",
                    flush=True
                )

                config = create_live_config()

                async with client.aio.live.connect(

                    model=LIVE_MODEL,

                    config=config

                ) as session:

                    print(
                        "Gemini接続完了！",
                        flush=True
                    )

                    # 初回だけあいさつ
                    if not greeted:

                        await greeting(
                            session,
                            player
                        )

                        greeted = True

                    # 接続を維持して繰り返し会話
                    while True:

                        start_time = await listen_and_send(
                            session,
                            threshold,
                            microphone
                        )

                        user_text, robot_text, has_audio = await asyncio.wait_for(
                            receive_and_play(session, player, start_time),
                            timeout=RESPONSE_TIMEOUT
                        )

                        # 管理命令は利用者の文字起こしで判定する。
                        reboot = is_reboot_command(user_text)
                        shutdown = is_shutdown_command(user_text)
                        if reboot or shutdown:
                            phrase = "再起動します" if reboot else "終了します"
                            accepted = {phrase} if reboot else {phrase, "しゅうりょうします"}
                            print("管理命令を検出", flush=True)
                            if not has_audio or normalize_command(robot_text) not in accepted:
                                await session.send_client_content(
                                    turns=types.Content(
                                        role="user",
                                        parts=[types.Part.from_text(text=f"「{phrase}」とだけ音声で話してください。")]
                                    ),
                                    turn_complete=True
                                )
                                _, robot_text, has_audio = await asyncio.wait_for(
                                    receive_and_play(session, player), timeout=RESPONSE_TIMEOUT
                                )
                            if has_audio and normalize_command(robot_text) in accepted:
                                if reboot:
                                    if await reboot_raspberry_pi():
                                        return
                                else:
                                    await asyncio.sleep(1.0)
                                    print("ロボキューを終了します。", flush=True)
                                    return
                            else:
                                print("管理命令の案内を確認できないため中止しました。", flush=True)

                        # スピーカーからの残響対策
                        await asyncio.sleep(0.1)

            except asyncio.CancelledError:

                raise

            except Exception as e:

                print(
                    f"通信・音声エラー: {e}",
                    flush=True
                )

                await player.abort()

                print(
                    "Geminiに再接続します...",
                    flush=True
                )

                await asyncio.sleep(1)

    finally:

        await player.abort()

        await microphone.stop()
        await client.aio.aclose()

# ==========================================
# メイン処理
# ==========================================

async def main():

    print("=" * 45)
    print("  ロボキュー 高速リアルタイム音声会話版")
    print("=" * 45)

    # 必要なコマンドの確認
    for command in [
        "pw-record",
        "pw-play",
        "wpctl"
    ]:

        if shutil.which(command) is None:

            print(
                f"エラー: {command} がありません。"
            )

            return

    # USBオーディオ設定
    setup_audio_devices()

    # 周囲の雑音を測定
    threshold = await measure_ambient_threshold()

    print("\nロボキュー起動準備完了！")
    print("終了するときは Ctrl+C を押してください。")

    # 会話開始
    await conversation_loop(threshold)

# ==========================================
# プログラム開始
# ==========================================

if __name__ == "__main__":

    try:

        asyncio.run(main())

    except KeyboardInterrupt:

        print("\nロボキューを終了します。")