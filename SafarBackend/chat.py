import os

from sarvamai import SarvamAI

from safar.config import llm_model, sarvam_ready

if not sarvam_ready():
    raise SystemExit("Set SARVAM_API_KEY and SAFAR_ENABLE_SARVAM=true in SafarBackend/.env first.")

client = SarvamAI(api_subscription_key=os.getenv("SARVAM_API_KEY", "").strip())
reply = client.chat.completions(
    model=llm_model(),
    messages=[{"role": "user", "content": "Welcome a traveler to Safar in one short sentence."}],
)
print(reply.choices[0].message.content)
