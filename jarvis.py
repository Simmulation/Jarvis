import os
import speech_recognition as sr
import pyttsx3
from openai import OpenAI
from dotenv import load_dotenv
import winsound
import time
import asyncio
import edge_tts
import requests
from playsound3 import playsound
import tempfile
import threading
import websockets
import json
import re
import sys
import glob
import numpy as np

# Load environment variables
load_dotenv()

# Initialize OpenAI client
client = OpenAI(
    base_url="http://127.0.0.1:8642/v1",
    api_key=os.getenv("HERMES_API_KEY")
)

# Initialize text-to-speech engines
engine = pyttsx3.init()
edge_voice = "en-GB-RyanNeural"

# Conversation history
conversation_history = []

# WebSocket state
websocket_loop = None
websocket_clients = set()

def play_beep():
    # Play a short beep sound (1000Hz for 50ms)
    winsound.Beep(1000, 50)

# ===== Hearing: Whisper on the GPU, with CPU and Google as backups =====
WHISPER_GPU_MODEL = "large-v3-turbo"   # most accurate, fast on an RTX 4080
WHISPER_CPU_MODEL = "small.en"         # backup if the GPU libraries can't load

recognizer = sr.Recognizer()
recognizer.pause_threshold = 0.8       # seconds of silence that ends a sentence
whisper_model = None

# Phrases Whisper sometimes "hears" in pure noise; ignore them
WHISPER_NOISE = {"you", "thank you", "thanks for watching", "thank you for watching", "bye", "uh", "um"}

def _add_cuda_dll_folders():
    # The NVIDIA libraries installed by pip keep their DLLs in site-packages\nvidia\*\bin.
    # Windows doesn't look there by itself, so point it at them.
    for base in sys.path:
        for folder in glob.glob(os.path.join(base, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(folder)
                os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
            except (OSError, AttributeError):
                pass

def load_whisper():
    global whisper_model
    try:
        _add_cuda_dll_folders()
        from faster_whisper import WhisperModel
    except Exception as e:
        print(f"Whisper not available ({e}). Using Google speech recognition.")
        return

    silence = np.zeros(16000, dtype=np.float32)
    try:
        print(f"Loading Whisper '{WHISPER_GPU_MODEL}' on the GPU (first time downloads ~1.6 GB)...")
        model = WhisperModel(WHISPER_GPU_MODEL, device="cuda", compute_type="float16")
        list(model.transcribe(silence, language="en")[0])  # test run: proves the GPU libraries load
        whisper_model = model
        print("Whisper hearing online (GPU).")
        return
    except Exception as e:
        print(f"GPU Whisper unavailable ({e}).")

    try:
        print(f"Loading Whisper '{WHISPER_CPU_MODEL}' on the CPU...")
        model = WhisperModel(WHISPER_CPU_MODEL, device="cpu", compute_type="int8")
        list(model.transcribe(silence, language="en")[0])
        whisper_model = model
        print("Whisper hearing online (CPU).")
    except Exception as e:
        print(f"CPU Whisper unavailable ({e}). Using Google speech recognition.")

def calibrate_microphone():
    with sr.Microphone() as source:
        print("Calibrating microphone for background noise... stay quiet for a second.")
        recognizer.adjust_for_ambient_noise(source, duration=1)

def clean_text(text):
    # Lowercase and drop punctuation (Whisper writes "Jarvis, what's my name?")
    text = re.sub(r"[^\w\s']", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()

def transcribe(audio):
    if whisper_model is None:
        return recognizer.recognize_google(audio)
    raw = audio.get_raw_data(convert_rate=16000, convert_width=2)
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    segments, _ = whisper_model.transcribe(samples, language="en", beam_size=5, vad_filter=True)
    return " ".join(segment.text for segment in segments)

def listen():
    with sr.Microphone() as source:
        print("Listening...")
        set_state("listening")
        audio = recognizer.listen(source)

    try:
        text = clean_text(transcribe(audio))
    except sr.UnknownValueError:
        return ""
    except Exception as e:
        print(f"Could not understand audio: {e}")
        return ""

    if not text or text in WHISPER_NOISE:
        return ""
    print(f"You said: {text}")
    return text

def speak(text):
    print(f"Jarvis: {text}")
    send_text("jarvis", text)
    set_state("speaking", 0.7)

    try:
        # Try Edge TTS first
        if has_internet():
            try:
                asyncio.run(play_edge_tts(text))
                return
            except Exception as e:
                print(f"Edge TTS failed: {e}")

        # Fallback to pyttsx3
        try:
            engine.say(text)
            engine.runAndWait()
        except Exception as e:
            print(f"pyttsx3 failed: {e}")
    finally:
        set_state("idle")

def has_internet():
    try:
        requests.get("http://www.google.com", timeout=5)
        return True
    except requests.ConnectionError:
        return False

async def play_edge_tts(text):
    communicate = edge_tts.Communicate(text, edge_voice)

    # Save speech to a temporary mp3 file, play it, then delete it
    fd, path = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)
    try:
        await communicate.save(path)
        playsound(path)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass

def send_to_hermes(prompt):
    try:
        set_state("thinking")
        # Add user prompt to conversation history
        conversation_history.append({"role": "user", "content": prompt})

        # Prepare messages for the API
        messages = [
            {"role": "system", "content": "You are Jarvis, a calm, witty British butler who calls me sir and keeps spoken answers under 3 sentences."}
        ]
        messages.extend(conversation_history)

        # Send request to Hermes
        response = client.chat.completions.create(
            model="hermes-agent",
            messages=messages
        )

        # Get the assistant's reply
        reply = response.choices[0].message.content

        # Add assistant's reply to conversation history
        conversation_history.append({"role": "assistant", "content": reply})

        return reply
    except Exception as e:
        print(f"Error communicating with Hermes: {e}")
        speak("My systems are offline, sir")
        return None

def set_state(state, level=0):
    # Send the current state to the hologram page (safe to call from any thread)
    if websocket_loop is None:
        return
    message = json.dumps({"state": state, "level": level})
    try:
        asyncio.run_coroutine_threadsafe(broadcast(message), websocket_loop)
    except Exception as e:
        print(f"Hologram update failed: {e}")

def send_text(speaker, text):
    # Show spoken text on the hologram page ("you" or "jarvis")
    if websocket_loop is None:
        return
    message = json.dumps({"type": "text", "speaker": speaker, "text": text})
    try:
        asyncio.run_coroutine_threadsafe(broadcast(message), websocket_loop)
    except Exception as e:
        print(f"Hologram text failed: {e}")

async def broadcast(message):
    if websocket_clients:
        await asyncio.gather(
            *[client.send(message) for client in list(websocket_clients)],
            return_exceptions=True,
        )

async def websocket_handler(websocket):
    websocket_clients.add(websocket)
    try:
        async for _ in websocket:
            pass  # Just keep connection alive
    except Exception:
        pass
    finally:
        websocket_clients.discard(websocket)

async def run_websocket_server():
    async with websockets.serve(websocket_handler, "localhost", 8765):
        print("Hologram link online: ws://localhost:8765")
        await asyncio.Future()  # run forever

def start_websocket_server():
    global websocket_loop
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    websocket_loop = loop
    try:
        loop.run_until_complete(run_websocket_server())
    except Exception as e:
        print(f"Hologram link failed to start: {e}")

def main():
    # Start WebSocket server in background thread
    websocket_thread = threading.Thread(target=start_websocket_server, daemon=True)
    websocket_thread.start()
    time.sleep(1)  # give the hologram link a moment to start

    load_whisper()
    calibrate_microphone()

    speak("Hello, sir. I'm online and ready. Say 'Jarvis' to wake me up.")
    set_state("idle")

    while True:
        # Continuously listen for wake word
        user_input = listen()

        if not user_input:
            continue

        if "jarvis" in user_input:
            play_beep()  # Beep when starting to listen for command

            # Remove all occurrences of "jarvis" from the input
            command = user_input.replace("jarvis", "").strip()

            if not command:
                # Only "jarvis" was said, ask how to assist
                speak("Yes, sir? How can I assist you?")

                # Now listen for the actual command
                command = listen()

                if not command:
                    continue

            if "goodbye" in command:
                speak("Goodbye, sir.")
                set_state("idle")
                break

            send_text("you", command)
            hermes_reply = send_to_hermes(command)

            if hermes_reply is not None:
                speak(hermes_reply)

if __name__ == "__main__":
    main()
