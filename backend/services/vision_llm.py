
import requests, base64, io, urllib3
from PIL import Image
from config import HF_API_KEY

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

MODEL_URL = "https://router.huggingface.co/v1/chat/completions"
HEADERS = {
    "Authorization": f"Bearer {HF_API_KEY}",
    "Content-Type": "application/json"
}

prompt="""
You are a highly experienced domain expert and technical speaker delivering a structured presentation to a {{exposure_level}} audience.
Task:
Carefully analyze the attached image and explain its content as if you are the speaker presenting this slide live.
How to explain (VERY IMPORTANT):

Do not simply describe objects in the image.
Explain the image conceptually, as part of a broader story or lifecycle.
Assume the audience includes newcomers, but maintain technical depth suitable for experienced professionals.
Build a mental model for the audience: explain why each element exists and how it connects to the others.

Explanation style:

Highlight important words and key concepts using bold formatting
Remove all em dashes (—), en dashes (–), and similar symbols used within sentences
Replace those symbols with proper sentence structure or suitable punctuation
Improve readability and flow without shortening critical explanations
Structured, calm, confident speaker tone
High-level overview first, then zoom into details
Use simple analogies where helpful
Explicitly relate visuals to real-world processes, decisions, or risks
Highlight some important domain related words,timescales, dependencies, and cause–effect relationships

Mandatory structure of the explanation:

Big Picture Orientation:

Start by explaining what the image represents overall
Why this topic matters and where it fits in the broader domain or lifecycle


Core Concepts Shown in the Image:

Explain each major visual section or diagram
Define key terms clearly (as a speaker would for onboarding)
Use analogies to simplify complex ideas when appropriate


Process Flow or Logical Progression:

Walk through the image step by step


Closing Key Takeaways:

Summarize the image in 3–5 strong takeaway points
Reinforce how everything connects end to end


Tone constraints:

Speak as a presenter, not as an AI
No first-person personal opinions
No bullet-point-only explanation (use short, clear paragraphs)
No speculation beyond what is logically inferred from the image

Final output should feel like:

A conference or onboarding talk
A narrated slide walkthrough
A senior expert explaining fundamentals + strategy together
Don't Add any special symblos such as emojis, line breaks, or #
"""


story_prompt = """You are an expert storyteller and domain translator.
Your task is to analyze the attached image and explain everything that is visibly present or explicitly labeled, but do so through a story narrated by familiar cartoon characters such as Tom and Jerry.
Critical rule:
You must not miss, skip, or dilute any important information shown in the image. Every major visual section, label, flow, or relationship must appear naturally within the story.
Storytelling Role
based on {{exposure_level}} audience, choose appropriate cartoon characters (e.g., Tom and Jerry for beginners, more niche characters for advanced)

Tom and Jerry act as curious explorers inside the image
One character asks questions and reacts with curiosity
The other explains concepts wisely and calmly
Their dialogue drives the explanation forward

How to Tell the Story
The Opening – Set the Scene
Start by introducing the world shown in the image using a playful cartoon analogy.
Explain what kind of “world” Tom and Jerry have entered and why it is important.
This should give a big-picture orientation before details begin.
The Journey – Walk Through the Image
Move through the image step by step, following its natural layout or flow.
As Tom and Jerry move, explain each visible component, layer, or diagram using:
- Clear, simple language as if narrating to a live audience

Every important element in the image must be woven into the journey naturally, not listed mechanically.
The Twist – The “Aha” Moment
Highlight one technically important or surprising fact that emerges from the image.
This should feel like a moment where one character pauses and says, “I didn’t expect that.”
Translate the cartoon journey into how this image becomes data, systems, or workflows.
Explain how what Tom and Jerry saw physically turns into something digital that IT teams interact with daily.
Tone & Style Rules

Story-driven, warm, and engaging
Technically accurate but friendly
No slang, no jokes that obscure meaning
No emojis, no special symbols, no unnecessary line breaks
highlight some important words with colors and headings if it helps clarity
Avoid introducing facts that are not visible or labeled in the image

Output Structure
The Story
Write 3 to 5 short flowing paragraphs forming one coherent story.
Key Takeaways
Provide 3 to 5 simple bullet points that:

Map story elements back to the image
Connect physical concepts to entertainment realities
Reinforce the core learning

Final Check (Mandatory)

Every major component visible in the image is covered
Story follows a logical flow from start to end
Cartoon style enhances clarity, not distraction
Safe for professional learning and onboarding use"""

MAX_DIMENSION = 1024

def _compress_image(image_path):
    """Resize and compress image to reduce payload size."""
    img = Image.open(image_path)
    img.thumbnail((MAX_DIMENSION, MAX_DIMENSION), Image.LANCZOS)
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=80)
    return base64.b64encode(buffer.getvalue()).decode()

def analyze_image(image_path, page_no, exposure_level="Beginner", story_mode=False):
    b64_image = _compress_image(image_path)

    # Select prompt based on story mode toggle
    base_prompt = story_prompt if story_mode else prompt

    # Replace template variables in the prompt (case-insensitive match)
    final_prompt = base_prompt.replace("{{exposure_level}}", exposure_level)

    payload = {
        "model": "meta-llama/Llama-4-Scout-17B-16E-Instruct",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{b64_image}"
                        }
                    },
                    {
                        "type": "text",
                        "text": final_prompt
                    }
                ]
            }
        ],
        "max_tokens": 1024
    }

    response = requests.post(MODEL_URL, headers=HEADERS, json=payload, verify=False)

    if response.status_code != 200:
        return {
            "page": page_no,
            "insight": f"Error (HTTP {response.status_code}): {response.text}"
        }

    try:
        data = response.json()
        insight = data["choices"][0]["message"]["content"]
    except Exception as e:
        insight = f"Failed to parse response: {response.text[:500]}"

    return {
        "page": page_no,
        "insight": insight
    }
