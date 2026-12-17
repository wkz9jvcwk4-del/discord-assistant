import discord
import os, sqlite3, time, datetime, logging
from discord import app_commands as ac
from discord.ext import tasks

owner = int(os.environ["OWNER_ID"])
server = discord.Object(int(os.environ["GUILD_ID"]))
db = sqlite3.connect(os.getenv("DB_PATH","assistant.db"), isolation_level=None)
db.execute("CREATE TABLE IF NOT EXISTS reminders(due INTEGER, body TEXT)")
intents = discord.Intents.default()
intents.message_content = True
class Assistant(discord.Client):
    async def setup_hook(self):
        await tree.sync(guild=server)
        deliver.start()
        watch.start()
        self.preview_task = asyncio.create_task(admin_preview())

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

class MessageContext:
    def __init__(self, message):
        self.user = message.author
        self.guild = message.guild
        self.channel = message.channel
        self.created_at = message.created_at
        self.response = self

    async def send_message(self, text, ephemeral=True):
        await self.channel.send(text)


usage = {
    "ping": "", "ticket": "", "close": "",
    "announce": "message", "channel": "name",
    "remind": "minutes message", "timeout": "@member minutes reason",
    "role": "@member @role [remove]",
}


async def arguments(ctx, name, body):
    if not usage[name]:
        if body:
            raise ValueError
        return ()
    if not body:
        raise ValueError
    if name in ("announce", "channel"):
        if len(body) > (90 if name == "channel" else 2000):
            raise ValueError
        return (body,)
    if name == "remind":
        minutes, text = body.split(maxsplit=1)
        if not 1 <= int(minutes) <= 525600 or len(text) > 1800:
            raise ValueError
        return int(minutes), text
    import re
    first, rest = body.split(maxsplit=1)
    match = re.fullmatch(r"<@!?(\d+)>|(\d+)", first)
    if not match:
        raise ValueError
    member = await ctx.guild.fetch_member(int(match[1] or match[2]))
    if name == "timeout":
        minutes, reason = rest.split(maxsplit=1)
        if not 1 <= int(minutes) <= 40320 or len(reason) > 400:
            raise ValueError
        return member, int(minutes), reason
    match = re.fullmatch(r"(?:<@&(\d+)>|(\d+))( remove)?", rest)
    if not match:
        raise ValueError
    target = ctx.guild.get_role(int(match[1] or match[2]))
    if target is None:
        raise ValueError
    return member, target, bool(match[3])


@bot.event
async def on_message(message):
    if (not message.guild or message.guild.id != server.id or message.author.bot
            or message.webhook_id or not message.content.startswith("$")):
        return
    parts = message.content.split(maxsplit=1)
    name = parts[0][1:].lower()
    ctx = MessageContext(message)
    if name == "help":
        return await ctx.send_message("\n".join(
            f"`${k} {v}`" for k,v in usage.items()
            if ctx.user.id == owner or k in ("ping","ticket")))
    if name not in usage:
        return
    command_obj = tree.get_command(name, guild=server)
    try:
        for check in command_obj.checks:
            if not await discord.utils.maybe_coroutine(check, ctx):
                return await ctx.send_message("Only the configured owner can do that.")
        args = await arguments(ctx, name, parts[1].strip() if len(parts)>1 else "")
        await command_obj.callback(ctx, *args)
    except ac.CommandOnCooldown as error:
        await ctx.send_message(f"Try again in {error.retry_after:.0f} seconds.")
    except ValueError:
        await ctx.send_message(f"Check permissions and usage — `${name} {usage[name]}`")
    except discord.HTTPException:
        await ctx.send_message("Check permissions, member ID and role hierarchy.")



import aiohttp
import re
import math
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

FEED = "https://slickdeals.net/newsearch.php?mode=frontpage&searcharea=deals&searchin=first&rss=1"
db.execute("CREATE TABLE IF NOT EXISTS watch_sent(id TEXT PRIMARY KEY, sent INTEGER)")

def leads(xml, now):
    results = {}
    for item in ET.fromstring(xml).findall("./channel/item"):
        title = " ".join(item.findtext("title","").split())
        url = item.findtext("link","").split("?")[0]
        link = re.fullmatch(r"https://slickdeals\.net/f/(\d+)[\w%-]*", url)
        price = re.search(r"\$([\d,]+(?:\.\d{1,2})?)", title)
        if not link or not price or title.count("$") != 1 or price.start() < 5:
            continue
        if re.search(r"gift card|subscription|digital|membership|coupon|trade.in|per month|/mo|expired|cashback|cash back|alcohol|ammo|firearm|tobacco|vape|lottery|gambling|% off|w/ S&S",title,re.I):
            continue
        try:
            age = now - parsedate_to_datetime(item.findtext("pubDate","")).timestamp()
            cost = float(price[1].replace(",",""))
        except (TypeError, ValueError, OverflowError):
            continue
        if not 0 <= age < 21600 or not 0 < cost <= 100000:
            continue
        ident = link[1]
        if db.execute("SELECT 1 FROM watch_sent WHERE id=?", (ident,)).fetchone():
            continue
        query = title[:price.start()].strip()[:70]
        sold = "https://www.ebay.com/sch/i.html?LH_Sold=1&LH_Complete=1&_nkw="+quote_plus(query)
        target = math.ceil((cost*1.08+10+20)/0.85)
        line = (f"**{discord.utils.escape_markdown(title[:140])}**\n"
                f"Sell for ~${target:,} to net $20 · [Deal]({url}) · [Sold comps]({sold})")
        results[ident] = (age, line)
    return sorted(results.items(),key=lambda pair: pair[1][0])

async def send_digest():
    now = int(time.time())
    last = db.execute("SELECT MAX(sent) FROM watch_sent").fetchone()[0]
    if last and now-last < 21600:
        return
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25)) as session:
        async with session.get(FEED) as response:
            response.raise_for_status()
            items = leads(await response.read(), now)
    print("US watch candidates",len(items),flush=True)
    body = ("**US resale leads • Slickdeals**\nProfit unverified. Check stock and matching sold prices. "
            "Targets assume 8% purchase tax, free inbound shipping, $10 outbound and 15% selling fees.")
    selected = []
    for ident, (_,line) in items:
        if len(body)+len(line)>1950:
            continue
        body += "\n\n"+line
        selected.append((ident,now))
        if len(selected)==3:
            break
    if selected:
        user = bot.get_user(owner) or await bot.fetch_user(owner)
        await user.send(body, suppress_embeds=True)
        db.executemany("INSERT OR REPLACE INTO watch_sent VALUES (?,?)",selected)
        db.execute("DELETE FROM watch_sent WHERE sent<?",(now-2592000,))
        print("US watch DM delivered",len(selected),flush=True)

@tasks.loop(minutes=30)
async def watch():
    await bot.wait_until_ready()
    try:
        await send_digest()
    except Exception as exc:
        print("US watch error",type(exc).__name__,getattr(exc,"status",None),flush=True)

import asyncio
import unicodedata

async def admin_preview():
    await bot.wait_until_ready()
    if time.time() > datetime.datetime.fromisoformat("2026-12-17T07:40:00+00:00").timestamp():
        return
    guild = bot.get_guild(server.id)
    def key(c):
        return re.sub("[^a-z]", "", unicodedata.normalize("NFKC",c.name).lower())
    channels = guild.text_channels
    matches = [c for c in channels if key(c)=="administrationchat"]
    if not matches:
        matches = [c for c in channels if key(c)=="adminchat"]
    if len(matches)!=1:
        print("Preview candidates",[(c.id,c.name,c.category.name if c.category else "") for c in [*channels,*guild.threads] if any(k in key(c)+ (key(c.category) if c.category else "") for k in ("chat","admin","staff","mod","team","management","leadership","owner"))],flush=True)
        return
    ch = matches[0]
    db.execute("CREATE TABLE IF NOT EXISTS one_time_posts (id TEXT PRIMARY KEY)")
    if not db.execute("INSERT OR IGNORE INTO one_time_posts VALUES ('admin-sample-1')").rowcount:
        return
    msg = await ch.send(
        "**SAMPLE • US resale alert**\n"
        "**Nintendo Switch 2 game — The Legend of Zelda: Ocarina of Time**\n"
        "Example buy price **$60** · Target sale **$112** · Estimated profit **$20.40**\n"
        "Assumes $4.80 purchase tax, free inbound shipping, $10 outbound shipping and a 15% selling fee.\n"
        "The target is a calculation. Check matching sold listings and current stock before buying.\n"
        "[Slickdeals listing](https://slickdeals.net/f/20545902-nintendo-the-legend-of-zelda-ocarina-of-time-switch-2-59-97-free-shipping-w-walmart-or-on-35) · [eBay sold listings](https://www.ebay.com/sch/i.html?_nkw=ocarina+of+time+switch+2&LH_Complete=1&LH_Sold=1)",
        suppress_embeds=True, silent=True)
    print("Preview sent",ch.name,msg.jump_url,flush=True)

if __name__ == "__main__":
    if not os.getenv("DISCORD_TOKEN"):
        raise SystemExit("Set DISCORD_TOKEN in Railway Variables and redeploy.")
    try:
        bot.run(os.environ["DISCORD_TOKEN"])
    except discord.PrivilegedIntentsRequired:
        logging.warning("Message Content Intent unavailable. Using slash commands only.")
        intents.message_content = False
        bot = Assistant(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        tree = ac.CommandTree(bot)
        for name in usage:
            tree.add_command(globals()[name], guild=server)
        tree.error(failed)
        bot.run(os.environ["DISCORD_TOKEN"])
