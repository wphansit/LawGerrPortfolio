"""
Echo — Discord Relay
--------------------
Bridges Discord DMs / channel mentions to the Echo Core AI triage logic.
"""

import sys
import os
import json
import discord
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import DISCORD_TOKEN, WEBAPP_URL
from echo_core import ask_echo, _redis

# -- Discord UI Components ---------------------------------------------------

class IntakeModal(discord.ui.Modal, title='📝 Open New Case (LawGerr Intake)'):
    question = discord.ui.TextInput(
        label='Describe your legal inquiry or case facts',
        style=discord.TextStyle.paragraph,
        placeholder='Please explain the events and legal points you want us to analyze...',
        required=True,
        min_length=10,
        max_length=2000,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        from tools import dispatch_tool
        result = dispatch_tool("redis_push_intake", {
            "question": self.question.value,
            "source": f"discord:{interaction.user.name} ({interaction.user.id})"
        })
        
        if result.startswith("REJECTION"):
            await interaction.followup.send(f"❌ **Request Rejected (Initial Screening)**\n\n{result}", ephemeral=True)
            return

        import re
        case_id_match = re.search(r"ID: (DS\w+)", result)
        link_text = ""
        if case_id_match:
            case_id = case_id_match.group(1)
            link_text = f"\n🔗 [Click here to track status]({WEBAPP_URL}/?case_id={case_id})"

        await interaction.followup.send(f"✅ **Case Submitted Successfully!**\n{result}{link_text}", ephemeral=True)

class StatusModal(discord.ui.Modal, title='🔍 Check Case Status'):
    case_id = discord.ui.TextInput(
        label='Case ID',
        placeholder='e.g. DS240412ABCD',
        required=True,
        min_length=6,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        from tools import dispatch_tool
        result = dispatch_tool("redis_get_job", {"case_id": self.case_id.value})
        
        try:
            data = json.loads(result)
            status_map = {
                "queued": "⏳ Queued",
                "processing": "⚙️ Analyzing",
                "completed": "✅ Completed (View on Web)",
                "error": "❌ System Error",
            }
            status_text = status_map.get(data.get("status"), data.get("status"))
            note = data.get("note", "-")
            
            link_text = ""
            if data.get("status") == "completed":
                link_text = f"\n🔗 [Click here to view report]({WEBAPP_URL}/?case_id={self.case_id.value})"
            
            msg = f"**Case Status: {self.case_id.value}**\n📍 Status: {status_text}\n📝 Note: {note}{link_text}"
        except:
            msg = result

        await interaction.followup.send(msg, ephemeral=True)

class TriageView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Open New Case", style=discord.ButtonStyle.primary, emoji="📝")
    async def open_case(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(IntakeModal())

    @discord.ui.button(label="Check Case Status", style=discord.ButtonStyle.secondary, emoji="🔍")
    async def check_status(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(StatusModal())

    @discord.ui.button(label="Chat for Help", style=discord.ButtonStyle.success, emoji="💬")
    async def chat_help(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("You can ask me (Echo) questions directly! I'll search for relevant precedents and offer initial guidance.", ephemeral=True)

# -- Discord client ------------------------------------------------------------
intents = discord.Intents.default()
intents.message_content = True
bot = discord.Client(intents=intents)

@bot.event
async def on_ready():
    print(f"[Echo · Discord Relay] Online as {bot.user} (ID: {bot.user.id})")

@bot.event
async def on_message(message: discord.Message):
    if message.author == bot.user:
        return
    is_dm = isinstance(message.channel, discord.DMChannel)
    is_mention = bot.user in message.mentions
    if not (is_dm or is_mention):
        return
    content = message.content.replace(f"<@{bot.user.id}>", "").strip()
    if not content:
        await message.reply("How can I help? (Echo is ready)", view=TriageView())
        return
    async with message.channel.typing():
        try:
            reply = await ask_echo(str(message.channel.id), content, str(message.author), platform="discord")
        except Exception as e:
            reply = f"[Echo error] {type(e).__name__}: {e}"
    chunks = [reply[i:i + 1990] for i in range(0, len(reply), 1990)]
    for i, chunk in enumerate(chunks):
        if i == 0:
            await message.reply(chunk, view=TriageView())
        else:
            await message.channel.send(chunk)

if __name__ == "__main__":
    if not DISCORD_TOKEN:
        print("DISCORD_TOKEN not found. Bot cannot start.")
        sys.exit(1)
    bot.run(DISCORD_TOKEN)
