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
from io import BytesIO
import threading
import websockets
import json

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
websocket_server = None
websocket_clients = set()

def play_beep():
    # Play a short beep sound (1000Hz for 50ms)
    winsound.Beep(1000, 50)

def listen():
    recognizer = sr.Recognizer()
    with sr.Microphone() as source:
        print("Listening...")
        set_state("listening")
        audio = recognizer.listen(source)

    try:
        text = recognizer.recognize_google(audio)
        print(f"You said: {text}")
        return text.lower()
    except sr.UnknownValueError:
        return ""
    except sr.RequestError as e:
        print(f"Could not request results; {e}")
        return ""

def speak(text):
    print(f"Jarvis: {text}")
    set_state("speaking")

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

def has_internet():
    try:
        requests.get("http://www.google.com", timeout=5)
        return True
    except requests.ConnectionError:
        return False

async def play_edge_tts(text):
    communicate = edge_tts.Communicate(text, edge_voice)

    # Create a temporary audio file in memory
    audio_buffer = BytesIO()

    def write_stream(data):
        audio_buffer.write(data)

    await communicate.save(audio_buffer, write_stream)

    # Play the audio from memory
    audio_buffer.seek(0)
    playsound(audio_buffer)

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
    if websocket_server:
        message = json.dumps({"state": state, "level": level})
        asyncio.run_coroutine_threadsafe(broadcast(message), websocket_server)

async def broadcast(message):
    if websocket_clients:
        await asyncio.wait([client.send(message) for client in websocket_clients])

async def websocket_handler(websocket):
    websocket_clients.add(websocket)
    try:
        async for message in websocket:
            pass  # Just keep connection alive
    finally:
        websocket_clients.remove(websocket)

def start_websocket_server():
    global websocket_server
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    start_server = websockets.serve(websocket_handler, "localhost", 8765)
    websocket_server = loop.run_until_complete(start_server)
    print("Hologram link online: ws://localhost:8765")
    loop.run_until_complete(asyncio.Future())

def main():
    # Start WebSocket server in background thread
    websocket_thread = threading.Thread(target=start_websocket_server, daemon=True)
    websocket_thread.start()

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

            hermes_reply = send_to_hermes(command)

            if hermes_reply is not None:
                speak(hermes_reply)

if __name__ == "__main__":
    main()
