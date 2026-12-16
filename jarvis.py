import os
import speech_recognition as sr
import pyttsx3
from openai import OpenAI
from dotenv import load_dotenv
import winsound
import time

# Load environment variables
load_dotenv()

# Initialize OpenAI client
client = OpenAI(
    base_url="http://127.0.0.1:8642/v1",
    api_key=os.getenv("HERMES_API_KEY")
)

# Initialize text-to-speech engine
engine = pyttsx3.init()

# Conversation history
conversation_history = []

def play_beep():
    # Play a short beep sound (1000Hz for 50ms)
    winsound.Beep(1000, 50)

def listen():
    recognizer = sr.Recognizer()
    with sr.Microphone() as source:
        print("Listening...")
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
    engine.say(text)
    engine.runAndWait()

def send_to_hermes(prompt):
    try:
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

def main():
    speak("Hello, sir. I'm online and ready. Say 'Jarvis' to wake me up.")

    while True:
        # Continuously listen for wake word
        user_input = listen()

        if not user_input:
            continue

        if "jarvis" in user_input:
            play_beep()  # Beep when starting to listen for command

            # Check if there's a command after "jarvis"
            if len(user_input.split("jarvis")) > 1 and user_input.split("jarvis")[1].strip():
                # Remove "jarvis" and send the rest to Hermes
                command = user_input.replace("jarvis", "").strip()
                if "goodbye" in command:
                    speak("Goodbye, sir.")
                    break
                hermes_reply = send_to_hermes(command)

                if hermes_reply is not None:
                    speak(hermes_reply)
            else:
                # Only "jarvis" was said, ask how to assist
                speak("Yes, sir? How can I assist you?")

                # Now listen for the actual command
                command = listen()

                if not command:
                    continue

                if "goodbye" in command:
                    speak("Goodbye, sir.")
                    break

                hermes_reply = send_to_hermes(command)

                if hermes_reply is not None:
                    speak(hermes_reply)

if __name__ == "__main__":
    main()
