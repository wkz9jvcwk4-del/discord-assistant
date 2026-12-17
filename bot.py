import discord
import os, sqlite3, time, datetime, logging
from discord import app_commands as ac
from discord.ext import tasks

owner = int(os.environ["OWNER_ID"])
server = discord.Object(int(os.environ["GUILD_ID"]))
db = sqlite3.connect(os.getenv("DB_PATH","assistant.db"), isolation_level=None)
db.execute("CREATE TABLE IF NOT EXISTS reminders(due INTEGER, body TEXT)")
intents = discord.Intents.default()
class Assistant(discord.Client):
    async def setup_hook(self):
        await tree.sync(guild=server)
        deliver.start()

bot = Assistant(intents=intents, allowed_mentions=discord.AllowedMentions.none())
tree = ac.CommandTree(bot)

@tasks.loop(seconds=15)
async def deliver():
    await bot.wait_until_ready()
    for rid, body in db.execute("SELECT rowid,body FROM reminders WHERE due<=?", (time.time(),)).fetchall():
        try:
            user = bot.get_user(owner) or await bot.fetch_user(owner)
            await user.send("Reminder — "+body)
        except discord.HTTPException:
            db.execute("UPDATE reminders SET due=? WHERE rowid=?", (time.time()+300,rid))
        else:
            db.execute("DELETE FROM reminders WHERE rowid=?", (rid,))

def command(description, public=False):
    def register(fn):
        if not public:
            fn = ac.check(lambda i: i.user.id == owner)(fn)
        return tree.command(description=description,guild=server)(fn)
    return register

@tree.error
async def failed(i, error):
    send = i.followup.send if i.response.is_done() else i.response.send_message
    if isinstance(error, ac.CommandOnCooldown):
        return await send(f"Try again in {error.retry_after:.0f} seconds.", ephemeral=True)
    if isinstance(error, ac.CheckFailure):
        return await send("Only the configured owner can do that.", ephemeral=True)
    logging.error("Command failure %s",type(getattr(error,"original",error)).__name__)
    await send("Command failed. Check permissions, role hierarchy.", ephemeral=True)

@command("Send yourself a DM later")
async def remind(i, minutes:ac.Range[int,1,525600], text:ac.Range[str,1,1800]):
    db.execute("INSERT INTO reminders VALUES (?,?)",(int(time.time())+minutes*60,text))
    await i.response.send_message("Reminder saved.",ephemeral=True)

@command("Post a message here without pinging anyone")
async def announce(i, text:ac.Range[str,1,2000]):
    await i.channel.send(text)
    await i.response.send_message("Posted.",ephemeral=True)

@command("Create a text channel with default permissions")
async def channel(i, name:ac.Range[str,1,90]):
    ch = await i.guild.create_text_channel(name)
    await i.response.send_message(ch.mention,ephemeral=True)

@command("Give or remove a role below your own and the bot's")
async def role(i, member:discord.Member, role:discord.Role, remove:bool=False):
    if role.is_default() or role.managed or role >= i.guild.me.top_role or (
        i.user.id != i.guild.owner_id and (not i.user.guild_permissions.manage_roles or role >= i.user.top_role)):
        raise ValueError()
    await (member.remove_roles if remove else member.add_roles)(role)
    await i.response.send_message("Role updated.",ephemeral=True)

@command("Time out a member for a rule violation")
async def timeout(i, member:discord.Member, minutes:ac.Range[int,1,40320], reason:str):
    if i.user.id != i.guild.owner_id and (not i.user.guild_permissions.moderate_members or member.top_role >= i.user.top_role):
        raise ValueError()
    await member.timeout(datetime.timedelta(minutes=minutes),reason=reason)
    await i.response.send_message("Timeout applied.",ephemeral=True)

@command("Open a support channel visible to you, the owner, bot and admins",public=True)
@ac.checks.cooldown(1,600)
async def ticket(i):
    name = f"ticket-{i.user.id}"
    if discord.utils.get(i.guild.text_channels,name=name):
        return await i.response.send_message("You already have a ticket.",ephemeral=True)
    staff = i.guild.get_member(owner) or await i.guild.fetch_member(owner)
    access = discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
    ch = await i.guild.create_text_channel(name,overwrites={
        i.guild.default_role:discord.PermissionOverwrite(view_channel=False),
        i.user:access, staff:access, i.guild.me:access})
    await i.response.send_message(ch.mention,ephemeral=True)

@command("Lock the ticket for the original requester")
async def close(i):
    ch = i.channel
    if not isinstance(ch,discord.TextChannel) or not ch.name.startswith("ticket-"):
        return await i.response.send_message("Use in a ticket.",ephemeral=True)
    member = await i.guild.fetch_member(int(ch.name[7:]))
    await ch.set_permissions(member,view_channel=True,read_message_history=True,send_messages=False,add_reactions=False,send_messages_in_threads=False)
    await ch.edit(name="closed-"+str(ch.id))
    await i.response.send_message("Ticket closed.",ephemeral=True)

@command("Check that the bot is online", public=True)
async def ping(i):
    await i.response.send_message("Online. AI is disabled.", ephemeral=True)

if __name__ == "__main__":
    if not os.getenv("DISCORD_TOKEN"):
        raise SystemExit("Set DISCORD_TOKEN in Railway Variables and redeploy.")
    bot.run(os.environ["DISCORD_TOKEN"])
