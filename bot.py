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
    async def on_ready(self):
        guild=self.get_guild(server.id)
        if guild and guild.me:
            ticket_inventory(guild)
            print("Mention handler ready",self.user.id==guild.me.id,"display",guild.me.display_name,flush=True)

    async def setup_hook(self):
        synced=await tree.sync(guild=server)
        print("Ticket command synced",any(c.name=="tickets" for c in synced),flush=True)
        print("Ask registered",any(cmd.name=="ask" for cmd in synced),flush=True)
        self.add_view(Studio())
        studio_tick.start()
        deliver.start()
        watch.start()
        calendars.start()
        release_reminders.start()
        self.add_view(Hub())
        member_alerts.start()
        install_controls.start()
        self.on_message=on_message
        self.on_message_edit=monitor_edit
        self.on_raw_message_delete=monitor_delete
        self.on_raw_message_edit=guide_raw_edit
        self.on_raw_bulk_message_delete=guide_bulk_delete
        seed_monitors.start()
        refresh_guides.start()
        print("Member tools ready",flush=True)

bot = Assistant(intents=intents, allowed_mentions=discord.AllowedMentions.none())
tree = ac.CommandTree(bot)

@tasks.loop(seconds=15)
async def deliver():
    await bot.wait_until_ready()
    for rid, body in db.execute("SELECT rowid,body FROM reminders WHERE due<=?", (time.time(),)).fetchall():
        try:
            user = bot.get_user(owner) or await bot.fetch_user(owner)
            await user.send(embed=panel("⏰   Your reminder",discord.utils.escape_markdown(body),BLUE))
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
        if getattr(i.command,"name","")=="tickets": print("Ticket owner check failed",flush=True)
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
    if guide_root(message.channel):
        await guide_message(message)
    if message.author.bot or message.webhook_id:
        return await monitor_feed(message)
    if await mention_answer(message):
        return
    if (not message.guild or message.guild.id != server.id or message.author.bot
            or message.webhook_id or not message.content.startswith("$")):
        return
    parts = message.content.split(maxsplit=1)
    name = parts[0][1:].lower()
    ctx = MessageContext(message)
    if name=="tickets":
        if ctx.user.id!=owner or not ctx.user.guild_permissions.administrator:
            return await ctx.send_message("Ticket review requires the configured owner with Administrator permission.")
        view=discord.ui.View(timeout=180)
        button=discord.ui.Button(label="Open private ticket review",style=discord.ButtonStyle.primary)
        button.callback=tickets.callback
        view.add_item(button)
        return await message.channel.send("Owner controls • expires in 3 minutes",view=view,delete_after=180)
    if name=="drops":
        if message.channel.id==int(os.environ["DEAL_CHANNEL_ID"]) and time.monotonic()-getattr(bot,"last_menu",-100)>30:
            bot.last_menu=time.monotonic()
            return await message.channel.send("Browse releases privately with the buttons below.",view=Hub(),delete_after=90)
        return
    if name == "help":
        return await ctx.send_message("\n".join(
            f"`${k} {v}`" for k,v in usage.items()
            if ctx.user.id == owner or k in ("ping","ticket"))+"\n/drops · Private release menu\n/ask · Ask about a release")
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
db.execute("CREATE TABLE IF NOT EXISTS channel_sent(id TEXT PRIMARY KEY, sent INTEGER)")

def category(title):
    import unicodedata
    name = re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", title.casefold()).encode("ascii","ignore").decode())
    def has(pattern):
        return re.search(r"\b(?:" + pattern + r")\b", name)
    if has(r"nee ?dohs?"):
        return "NeeDoh"
    if has(r"shoes?|sneakers?|loafers?|boots?|cleats?|clogs?|sandals?|slippers?|footwear|air jordan \d+|nike (?:dunk|air max|air force 1|pegasus)|adidas (?:samba|gazelle|ultraboost)|new balance \d{3,4}|yeezy \d+"):
        if not has(r"racks?|organizers?|storage|trees?|cleaners?|cleaning|laces?|insoles?|socks?|bags?|covers?|shoe boxes|shoe box|dryer|polish|lego|hoodie|shirt|keychain|charm[s]?|snowshoes?|boot camp"):
            return "Shoes"
    if has(r"binders?|sleeves?|play ?mats?|deck box(?:es)?|top ?loaders?|storage|protectors?|plush|figures?|video game|nintendo switch|gift cards?"):
        return None
    if has(r"tcg|trading card game|collectible card game|ccg") or (
        has(r"pokemon|magic (?:the )?gathering|mtg|yu ?gi ?oh|lorcana|one piece|digimon|dragon ball|flesh and blood|star wars unlimited|gundam|riftbound|weiss schwarz|cardfight vanguard")
        and has(r"cards?|boosters?|etb|elite trainer box|decks?|tins?|blister|packs?|collection box|premium collection|prerelease|secret lair")
    ):
        return "TCG"


from html import unescape
from urllib.parse import urlsplit, parse_qsl, urlencode, quote

PRODUCT_PATHS = {
    "amazon.com": r"/(?:dp|gp/product)/[A-Z0-9]{10}\b",
    "walmart.com": r"^/ip/(?:[^/]+/)?\d+",
    "target.com": r"^/p/.*A-\d+",
    "bestbuy.com": r"^/(?:product|site)/.+/",
    "nike.com": r"^/t/.+/",
    "adidas.com": r"^/us/.+\.html$",
    "newbalance.com": r"^/pd/",
    "gamestop.com": r"/products/",
    "pokemoncenter.com": r"^/product/",
    "tcgplayer.com": r"^/product/\d+",
    "crocs.com": r"^/p/",
    "dickssportinggoods.com": r"^/p/",
    "footlocker.com": r"^/product/",
    "finishline.com": r"^/store/product/",
    "zappos.com": r"/product/\d+",
    "asos.com": r"/prd/\d+",
    "macys.com": r"^/shop/product/",
    "kohls.com": r"^/product/",
    "barnesandnoble.com": r"^/w/",
    "fivebelow.com": r"^/products/",
    "shop.app": r"^/products/\d+",
}

def product_url(raw, depth=0):
    if depth > 2 or len(raw)>8192:
        return
    try:
        parts = urlsplit(raw)
        params = parse_qsl(parts.query, max_num_fields=80)
    except ValueError:
        return
    domain = parts.netloc.lower().removeprefix("www.")
    if (parts.scheme == "https" and domain in PRODUCT_PATHS
            and re.search(PRODUCT_PATHS[domain],parts.path,re.I)
            and ".." not in parts.path and "\\" not in parts.path):
        keep = [(k,v) for k,v in params if k.lower() in
                {"sku","skuid","id","variant","color","size","pid","style","productid","th","psc"}
                or k.startswith("dwvar_")]
        path = quote(parts.path,safe="/%-._~")
        link = "https://"+parts.netloc+path+("?" + urlencode(keep) if keep else "")
        if len(link)<=550:
            return link
    for k,v in params:
        if k.lower() in {"u","url","murl","dest","destination","redirecturl","targeturl","dl","ued"}:
            direct = product_url(v,depth+1)
            if direct:
                return direct

async def retailer(session, markup):
    import asyncio
    urls = list(dict.fromkeys(unescape(v) for v in re.findall(r"""href=["']([^"']+)["']""",markup,re.I)))
    for url in urls[:4]:
        if re.fullmatch(r"https://slickdeals\.net/click\?[^\s]+",url):
            try:
                async with session.get(url,allow_redirects=False,timeout=aiohttp.ClientTimeout(total=4)) as resp:
                    url = resp.headers.get("Location","")
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                continue
        direct = product_url(url)
        if direct:
            return direct

def leads(xml, now):
    results = {}
    for item in ET.fromstring(xml).findall("./channel/item"):
        title = " ".join(item.findtext("title","").split())
        kind = category(title.split("$", 1)[0])
        if not kind:
            continue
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
        if db.execute("SELECT 1 FROM channel_sent WHERE id=?", (ident,)).fetchone():
            continue
        query = title[:price.start()].strip()[:70]
        sold = "https://www.ebay.com/sch/i.html?LH_Sold=1&LH_Complete=1&_nkw="+quote_plus(query)
        target = math.ceil((cost*1.08+10+20)/0.85)
        line = (f"**{kind} • {discord.utils.escape_markdown(title[:140])}**\n"
                f"Target sale **${target:,}** for $20 net\n[Deal]({url}) · [eBay sold]({sold})")
        results[ident] = (age, line, item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded",""))
    return sorted(results.items(),key=lambda pair: pair[1][0])

async def send_digest():
    now = int(time.time())
    guild = bot.get_guild(server.id)
    ch = guild.get_channel_or_thread(int(os.environ["DEAL_CHANNEL_ID"]))
    if not isinstance(ch,(discord.TextChannel,discord.Thread)):
        print("Delivery channel unavailable", flush=True)
        return
    perms = ch.permissions_for(guild.me)
    if not perms.view_channel or not (perms.send_messages_in_threads if isinstance(ch,discord.Thread) else perms.send_messages):
        print("Delivery permissions",perms.view_channel,perms.send_messages,flush=True)
        return
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25)) as session:
        async with session.get(FEED) as response:
            response.raise_for_status()
            candidates = leads(await response.read(), now)
        items = []
        for ident, (age,line,markup) in candidates:
            direct = await retailer(session, markup)
            buy = f"[Buy at {urlsplit(direct).netloc.removeprefix('www.')}]({direct}) · " if direct and len(line)+len(direct)<1660 else ""
            items.append((ident,(age,line.replace("[Deal](",buy+"[Slickdeals]("))))
    print("US watch candidates",len(items),flush=True)
    header = ("**US resale leads • Slickdeals**\nProfit unverified. Check stock and recent sold prices. "
              "Targets assume 8% purchase tax, free inbound shipping, $10 outbound and 15% selling fees.")
    records_by_id={k:v[1] for k,v in items}
    body, selected = header, []
    async def publish():
        msg = await broadcast(ch,"🏷️   US deals   ·   Slickdeals",body[len(header):].strip() if ch.permissions_for(ch.guild.me).embed_links else body,TEAL,"Verify price and stock   •   "+ASSUMPTIONS)
        db.executemany("INSERT OR REPLACE INTO recent_deals VALUES (?,?,?)",[(k,t,records_by_id[k]) for k,t in selected])
        db.executemany("INSERT OR REPLACE INTO channel_sent VALUES (?,?)",selected)
        print("Delivery confirmed",len(selected),msg.jump_url,flush=True)
    for ident, (_,line) in items:
        if selected and len(body)+len(line)+2 > 1990:
            await publish()
            body, selected = header, []
        if len(header)+len(line)+2 <= 1990:
            body += "\n\n"+line
            selected.append((ident,now))
    if selected:
        await publish()
    db.execute("DELETE FROM channel_sent WHERE sent<?",(now-2592000,))

@tasks.loop(minutes=30)
async def watch():
    await bot.wait_until_ready()
    try:
        await send_digest()
    except Exception as exc:
        print("US watch error",type(exc).__name__,getattr(exc,"status",None),flush=True)


import asyncio
import json
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
CALENDARS = {
    "SNKRS": "https://www.nike.com/launch?s=upcoming",
    "Bandai": "https://en.onepiece-cardgame.com/products/",
    "Elden": "https://eldenmonitors.com/calendar",
    "Sneaker News": "https://sneakernews.com/release-dates/",
    "SN Jordan": "https://sneakernews.com/air-jordan-release-dates/",
    "Nice Kicks": "https://www.nicekicks.com/sneaker-release-dates/",
}
db.execute("CREATE TABLE IF NOT EXISTS calendar_cache(src TEXT PRIMARY KEY, ts INTEGER, entries TEXT)")
db.execute("CREATE TABLE IF NOT EXISTS calendar_posts(day TEXT PRIMARY KEY)")

def clean_html(value):
    return " ".join(unescape(re.sub("<[^>]*>", " ",value)).split())

def launch_rows(src, page):
    if src == "SNKRS":
        data = json.loads(page.split('id="__NEXT_DATA__" type="application/json">')[1].split('</script>')[0])
        products = json.loads(data["props"]["pageProps"]["initialState"])["product"]
        times = {v["productId"]:v.get("startEntryDate") for v in products["launchViews"]["data"]["items"].values() if isinstance(v,dict) and "productId" in v}
        paths = {}
        for path, body in re.findall(r'href="(/launch/t/[\w-]+)"[^>]*>(.*?)</a>',page,re.S):
            for sku in re.findall(r'-([a-z0-9]{6}-\d{3})-release-date',body,re.I):
                paths[sku.upper()] = "https://www.nike.com"+path
        for p in products["products"]["data"]["items"].values():
            if p.get("isActive"):
                yield p, times.get(p["id"]) or p.get("commerceStartDate"), paths.get(p["styleColor"],CALENDARS[src])
    else:
        stream = "".join(json.loads(x)[1] for x in re.findall(r'self\.__next_f\.push\((\[1,.*?\])\)</script>',page))
        for match in re.finditer(r'\{"id":\d+,"createdAt":',stream):
            try:
                p,_ = json.JSONDecoder().raw_decode(stream,match.start())
            except ValueError:
                continue
            if p.get("region")=="US" and p.get("type")=="upcoming" and p.get("status")=="ACTIVE":
                yield p,p.get("finalDate"),CALENDARS[src]

def records(src,page):
    if src in ("Elden","SNKRS"):
        for p,stamp,url in launch_rows(src,page):
            if (not stamp or p.get("productType")!="FOOTWEAR" or p.get("currency")!="USD"
                    or p.get("merchGroup")!="US" or p.get("exclusiveAccess")):
                continue
            dt=datetime.datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(PACIFIC)
            yield dt.date().isoformat(),p["styleColor"],p.get("labelName") or p["title"],p.get("currentPrice"),url,dt.strftime("%I:%M %p %Z").lstrip("0")
    elif src=="Bandai":
        for url,body in re.findall(r'href="(https://en.onepiece-cardgame.com/products/[\w-]+\.html)" class="linkListColItem">(.*?)</a>',page,re.S):
            m=re.search(r'(?:BOOSTERS|DECKS) (.+?) \[([\w-]+)\] Release Date (\w+ \d+, \d{4})',clean_html(body))
            if m:
                yield datetime.datetime.strptime(m[3],"%B %d, %Y").date().isoformat(),m[2],"One Piece "+m[1],None,url,""
    elif src=="Nice Kicks":
        for raw in re.findall(r'data-nk-buy="([^"]+)"',page):
            try:
                p=json.loads(unescape(raw))
                day=datetime.datetime.strptime(p["d"].split(" —")[0],"%b %d, %Y").date()
                if p["sc"] and p["url"].startswith("https://www.nicekicks.com/"):
                    yield day.isoformat(),p["sc"],re.sub(r" \w+ 20\d\d Release Date.*","",p["n"]),str(p.get("rp","")).strip("$"),p["url"],""
            except (ValueError,TypeError,KeyError,AttributeError):
                continue
    else:
        for date,body in re.findall(r'class="release-date">\s*(\w+ \d+, \d{4})\s*</span>(.*?)(?=class="release-date">\s*\w+ \d+, \d{4}|\Z)',page,re.S):
            a=re.search(r'class="prod-name"[^>]+href="(https://sneakernews.com/[^"]+)">(.*?)</a>',body,re.S)
            details=clean_html(body)
            sku=re.search(r"Style Code: ([\w-]+) Region: US\b",details)
            price=re.search(r"Retail Price: \$(\d+)",details)
            if a and sku:
                yield datetime.datetime.strptime(date,"%B %d, %Y").date().isoformat(),sku[1],clean_html(a[2]),price[1] if price else None,a[1],""

async def refresh_calendar(session,src):
    try:
        async with session.get(CALENDARS[src]) as resp:
            resp.raise_for_status()
            page=await resp.text(errors="replace")
            rows=list(records(src,page))
            extract_assets(src,page)
        if rows:
            db.execute("INSERT OR REPLACE INTO calendar_cache VALUES (?,?,?)",(src,time.time(),json.dumps(rows)))
        print("Calendar",src,len(rows),flush=True)
    except Exception as exc:
        print("Calendar",src,type(exc).__name__,getattr(exc,"status",None),flush=True)

def calendar_digest(day):
    seen={}
    cache=dict(db.execute("SELECT src,entries FROM calendar_cache WHERE ts>?",(time.time()-43200,)))
    for src in CALENDARS:
        for date,sku,title,price,url,hour in json.loads(cache.get(src,"[]")):
            sku=sku.upper()
            if not re.fullmatch(r"[A-Z0-9-]{4,25}",sku) or not any(c.isdigit() for c in sku):
                continue
            if sku in seen:
                if seen[sku][0]==date:
                    seen[sku][-1].add(src)
                continue
            seen[sku]=[date,title,price,url,hour,{src}]
    lines=[]
    for sku,(date,title,price,url,hour,sources) in seen.items():
        if date!=day.isoformat() or not re.fullmatch(r"https://[^()<>\s]+",url):
            continue
        src=min(sources,key=list(CALENDARS).index)
        label=discord.utils.escape_markdown(title[:68])
        dollars=f" · {chr(36)}{price}" if re.fullmatch(r"\d+(\.\d+)?",str(price)) else ""
        order=datetime.datetime.strptime(hour.rsplit(" ",1)[0],"%I:%M %p").strftime("%H%M") if hour else "9999"
        if src=="SNKRS" and "/launch/t/" in url:
            buy,shop=url,"Nike SNKRS"
        elif src=="Bandai":
            buy,shop="https://www.target.com/s?searchTerm=one+piece+"+sku,"Target search"
        elif src=="Elden" or re.search(r"nike|jordan|kobe|lebron",title,re.I):
            buy,shop="https://www.nike.com/w?q="+sku,"Nike search"
        elif re.search("new balance",title,re.I):
            buy,shop="https://www.newbalance.com/search/?q="+sku,"New Balance search"
        elif re.search("adidas",title,re.I):
            buy,shop="https://www.adidas.com/us/search?q="+sku,"adidas search"
        elif re.search("vans",title,re.I):
            buy,shop="https://www.vans.com/en-us/search?q="+sku,"Vans search"
        else:
            buy,shop="https://www.google.com/search?tbm=shop&q="+quote_plus(title[:40]+" "+sku),"Shopping search"
        if src=="Bandai":
            market="https://www.tcgplayer.com/search/one-piece-card-game/product?productLineName=one-piece-card-game&q="+sku
            site="TCGplayer search"
        else:
            market="https://stockx.com/search?s="+sku
            site="StockX search"
        ts=int(datetime.datetime.combine(day,datetime.datetime.strptime(order,"%H%M").time(),PACIFIC).timestamp()) if hour else None
        lines.append((order,dict(label=label,sku=sku,price=float(price) if dollars else None,hour=hour,ts=ts,
                                 cards=src=="Bandai",buy=buy,shop=shop,market=market,url=url)))
    return [item for _,item in sorted(lines,key=lambda pair:pair[0])]

# Keep public listing metadata separate from calendar rows so cached dates still work.
db.execute("CREATE TABLE IF NOT EXISTS details(sku TEXT PRIMARY KEY, info TEXT)")
db.execute("CREATE TABLE IF NOT EXISTS briefing_state(k TEXT PRIMARY KEY, v TEXT)")

def details(sku):
    row=db.execute("SELECT info FROM details WHERE sku=?",(sku,)).fetchone()
    return json.loads(row[0]) if row else {}

def save_detail(sku, **kw):
    data=details(sku)
    data.update({k:v for k,v in kw.items() if v})
    db.execute("INSERT OR REPLACE INTO details VALUES (?,?)",(sku,json.dumps(data)))

def extract_assets(src,page):
    if src in ("Elden","SNKRS"):
        for p,_,_ in launch_rows(src,page):
            sku=p.get("styleColor")
            if not sku or p.get("productType")!="FOOTWEAR":
                continue
            raw=p.get("stockxLink") or ""
            link=dict(parse_qsl(urlsplit(raw).query)).get("url",raw)
            image=p.get("imageSrc") or ((p.get("images") or [{}])[0].get("url"))
            if image and image.startswith("https://static.nike.com.cn/a/images/"):
                image=image.replace("https://static.nike.com.cn/","https://static.nike.com/",1)
            segment=None
            if src=="Elden":
                segment=next((label for term,label in [("big-kids","Big kids"),("little-kids","Little kids"),("toddler","Toddler"),("baby","Baby")] if term in (p.get("slug") or "")),None)
            save_detail(sku,segment=segment,image=image if image and image.startswith("https://static.nike.com/") else None,
                        stockx=link if re.fullmatch(r"https://stockx.com/[\w-]+",link) else None)
    if src=="Bandai":
        for block in re.findall(r'class="linkListColItem">(.*?)</a>',page,re.S):
            sku=re.search(r"\[([A-Z]+-\d+)\]",clean_html(block))
            img=re.search(r'data-src="(/onepiececg/[^"]+)"',block)
            if sku and img:
                save_detail(sku[1],image="https://en.onepiece-cardgame.com"+unescape(img[1]))
    if src=="Nice Kicks":
        for raw in re.findall(r'data-nk-buy="([^"]+)"',page):
            try:
                p=json.loads(unescape(raw))
                if p.get("sc") and p.get("g") and p["g"][0].startswith("https://www.nicekicks.com/") and not details(p["sc"]).get("image"):
                    save_detail(p["sc"],image=p["g"][0])
            except (ValueError,KeyError,TypeError,AttributeError):
                continue

def stock_snapshot(page,sku,link):
    product=book=None
    for match in re.finditer(r'"product":\{',page):
        start=match.end()-1
        if '"urlKey"' not in page[start:start+300]:
            continue
        obj,_=json.JSONDecoder().raw_decode(page,start)
        if obj.get("urlKey")!=link.rsplit("/",1)[-1]:
            continue
        if sku in (obj.get("styleId") or "").split(" / "):
            product=obj
        if obj.get("market") and obj.get("variants") and not obj.get("lockSelling"):
            book=obj
            clock=re.findall(r'"dehydratedAt":(\d+)',page[:start])
            stamp=int(clock[-1])//1000 if clock else 0
    if not product or not book or product["id"]!=book["id"] or not stamp:
        return
    sizes={v["id"]:v.get("traits",{}).get("size") for v in product["variants"]}
    bids=[]
    for v in book["variants"]:
        state=(v.get("market") or {}).get("state") or {}
        amount=(state.get("highestBid") or {}).get("amount")
        if amount and sizes.get(v["id"]) and state.get("numberOfBids",0):
            bids.append((amount,sizes[v["id"]]))
    if bids:
        amount,size=max(bids)
        return dict(amount=amount,size=size,stamp=stamp,kind="StockX bid",link=link)

async def public_json(session,path):
    async with session.get("https://tcgcsv.com/tcgplayer/68/"+path) as resp:
        resp.raise_for_status()
        return (await resp.json(content_type=None))["results"]

async def enrich(entries):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
        groups=None
        blocked=False
        for item in entries:
            sku=item["sku"]
            data=details(sku)
            try:
                if item["cards"] and re.fullmatch("ST-\\d+",sku):
                    if groups is None:
                        groups=await public_json(session,"groups")
                    group=next((str(g["groupId"]) for g in groups if g["name"].startswith(sku+":")),None)
                    if not group:
                        continue
                    products=await public_json(session,group+"/products")
                    prices=await public_json(session,group+"/prices")
                    decks=[p for p in products if re.match(r"Starter Deck 0?"+str(int(sku[3:]))+r":",p["name"]) and "Display" not in p["name"]]
                    if len(decks)!=1:
                        continue
                    p=decks[0]
                    amount=next((x["marketPrice"] for x in prices if x["productId"]==p["productId"]),None)
                    async with session.get(item["url"]) as response:
                        response.raise_for_status()
                        msrp=re.search(r"MSRP USD \$([\d.]+)",clean_html(await response.text()))
                    if msrp and amount:
                        save_detail(sku,price=float(msrp[1]),image=p["imageUrl"],quote=dict(
                            amount=amount,stamp=int(time.time()),kind="TCGplayer market via TCGCSV",
                            link="https://www.tcgplayer.com/product/"+str(p["productId"])))
                elif data.get("stockx") and not blocked:
                    async with session.get(data["stockx"],allow_redirects=False) as resp:
                        if resp.status in (403,429):
                            blocked=True
                        resp.raise_for_status()
                        quote_data=stock_snapshot(await resp.text(errors="replace"),sku,data["stockx"])
                        if quote_data:
                            save_detail(sku,quote=quote_data)
                    await asyncio.sleep(0.6)
            except Exception as exc:
                print("Market check",sku,type(exc).__name__,getattr(exc,"status",None),flush=True)

def evaluate_drop(item):
    data=details(item["sku"])
    price=item["price"] or data.get("price")
    q=data.get("quote")
    if q and not 0<=time.time()-q["stamp"]<21600:
        q=None
    rank=0
    rating="MONITOR"
    metrics="Profit and ROI pending"
    if price:
        cost=price*1.08
        metrics=f"Sell at USD {math.ceil((cost+30)/.85)} for $20 net"
        if q:
            net=q["amount"]*.85-cost-10
            rank=net
            metrics=f"Est. net {net:+.2f} USD  ·  ROI {net/cost:+.1%}"
            if net<=0:
                rating="PASS"
            elif net>=20 and time.time()-q["stamp"]<3600 and q.get("size"):
                rating="COP"
    return rating,rank,price,q,metrics

TEAL=0x19B8A6
VIOLET=0x9381FA
BLUE=0x508AF6
GOLD=0xF4B449
CORAL=0xF26C74
ASSUMPTIONS="8% tax  •  15% fees  •  $10 shipping  •  Free inbound"
SYMBOLS={"Today":"☀️","Tomorrow":"📅","My picks":"⭐","Deals":"🏷️","Shoes":"👟","TCG":"🃏"}

def panel(title,body,colour=TEAL,footer=None):
    card=discord.Embed(title=title,description=body,colour=colour)
    if footer:
        card.set_footer(text=footer)
    return card

def short_name(label):
    return label.replace("One Piece STARTER DECK -","One Piece · ").replace("One Piece BOOSTER PACK -","One Piece · ").rstrip("- ")

def build_card(item,day):
    rating,rank,price,q,_=evaluate_drop(item)
    sku=item["sku"]
    info=details(sku)
    color,icon={"MONITOR":(GOLD,"🟡"),"PASS":(CORAL,"🔴"),"COP":(TEAL,"🟢")}[rating]
    name=short_name(item["label"])
    if info.get("segment") and info["segment"].lower() not in name.lower():
        name+=" · "+info["segment"]
    when=item["hour"] or "Time pending"
    if item["ts"]:
        when+=f"  ·  <t:{item['ts']}:R>"
    query=quote_plus("One Piece "+sku if item["cards"] else sku)
    shop=f"[{item['shop']}]({item['buy']})"
    if item["cards"]:
        shop+=f"  ·  [Walmart search](https://www.walmart.com/search?q={query})"
        market=f"[TCGplayer]({q['link'] if q else item['market']})"
    else:
        shop+=f"  ·  [Foot Locker search](https://www.footlocker.com/en/search?query={query})"
        market=f"[StockX]({info.get('stockx') or item['market']})  ·  [GOAT](https://www.goat.com/search?query={query})"
    market+=f"  ·  [eBay sold](https://www.ebay.com/sch/i.html?_nkw={query}&LH_Sold=1&LH_Complete=1)"
    retail=f"${price:,.2f}".removesuffix(".00") if price else "Price TBD"
    body=(f"• **Release**   {when}\n"
          f"• **Buy**   {shop}\n"
          f"• **Market**   {market}")
    if q and price:
        size=f"  ·  Size {q['size']}" if q.get("size") else ""
        sign="−" if rank<0 else "+"
        body+=f"\n\n{q['kind']}{size}  ·  **${q['amount']:,.2f}**  ·  <t:{q['stamp']}:R>"
        body+=f"\n**{sign}${abs(rank):,.2f}** est. net   ·   {rank/(price*1.08):+.1%} ROI"
    elif price:
        target=math.ceil((price*1.08+30)/.85)
        body+=f"\n\n**${target:,}** sale needed for $20 net  ·  Market unverified"
    else:
        body+="\n\nRetail and resale prices pending"
    card=panel(name,body,color,f"{sku}   •   Stock unverified")
    card.set_author(name=f"{icon}  {rating}   ·   {retail}   ·   {day:%b %d}")
    image=info.get("image") or ""
    if image.startswith(("https://static.nike.com/","https://www.nicekicks.com/","https://tcgplayer-cdn.tcgplayer.com/","https://en.onepiece-cardgame.com/")):
        card.set_thumbnail(url=image)
    return card

def agenda_heading(day,count):
    return f"## {day:%A, %B} {day.day}  ·  US drops\n-# {count} {'release' if count==1 else 'releases'} in this post  ·  Pacific time\n-# {ASSUMPTIONS}"

def plain_card(card):
    return f"**{card.title}**  ·  {card.author.name}\n{card.description}\n-# {card.footer.text}"

async def broadcast(ch,title,body,color,footer):
    if ch.permissions_for(ch.guild.me).embed_links:
        return await ch.send(embed=panel(title,body,color,footer),silent=True,view=Hub())
    return await ch.send(body,silent=True,suppress_embeds=True,view=Hub())

def state(k):
    return db.execute("SELECT v FROM briefing_state WHERE k=?",(k,)).fetchone()

def mark(k,v):
    db.execute("INSERT OR REPLACE INTO briefing_state VALUES (?,?)",(k,str(v)))

async def post_agenda(ch,day,entries):
    await enrich(entries)
    old=state("own-pin")
    if old:
        try:
            await ch.get_partial_message(int(old[0])).unpin()
            db.execute("DELETE FROM briefing_state WHERE k='own-pin'")
        except discord.HTTPException:
            print("Agenda previous pin unavailable",flush=True)
    order={"COP":0,"MONITOR":1,"PASS":2}
    def score(item):
        rating,rank,_,q,_=evaluate_drop(item)
        return order[rating],not bool(q),-rank
    ranked=sorted(entries,key=score)
    top=[i for i in ranked if evaluate_drop(i)[0]=="COP"][:3]
    ranked=top+[i for i in entries if i not in top]
    groups=[]
    for i,item in enumerate(ranked):
        card=build_card(item,day)
        if i==0 or i==len(top) or len(groups[-1])>=5 or sum(map(len,groups[-1]))+len(card)>5800:
            groups.append([])
        groups[-1].append(card)
    for i,group in enumerate(groups):
        key=f"cards-{day}-False-{i}"
        if state(key):
            continue
        heading=agenda_heading(day,len(group))
        if i==0 and top:
            heading+=f"\n**{len(top)} picks with qualifying bids**"
        if ch.permissions_for(ch.guild.me).embed_links:
            msg=await ch.send(heading,embeds=group,silent=True,view=Hub())
        else:
            msg=None
            for idx,card in enumerate(group):
                if state(key+str(idx)):
                    continue
                msg=await ch.send(plain_card(card),silent=True,suppress_embeds=True,view=Hub())
                mark(key+str(idx),msg.id)
        if msg:
            mark(key,msg.id)
            print("Agenda delivered",msg.jump_url,"cards",len(msg.embeds),flush=True)
        if msg and i==0 and top and ch.permissions_for(ch.guild.me).embed_links:
            try:
                await msg.pin(reason="Daily resale watch")
                old=state("own-pin")
                mark("own-pin",msg.id)
                if old:
                    await ch.get_partial_message(int(old[0])).unpin()
            except discord.HTTPException:
                print("Agenda pin unavailable",flush=True)

@tasks.loop(seconds=60)
async def release_reminders():
    await bot.wait_until_ready()
    try:
        now=datetime.datetime.now(PACIFIC)
        due={}
        for day in (now.date(),now.date()+datetime.timedelta(days=1)):
            for item in calendar_digest(day):
                ts=item["ts"]
                if ts and 780 < ts-time.time() <= 900 and not state(f"alert-{ts}"):
                    due.setdefault(ts,[]).append(item)
        for ts,batch in due.items():
            ch=bot.get_guild(server.id).get_channel_or_thread(int(os.environ["DEAL_CHANNEL_ID"]))
            body=f"**<t:{ts}:t>**   ·   <t:{ts}:R>\n"
            for idx,item in enumerate(batch):
                line=f"\n• [{item['label']}]({item['buy']}) · {item['sku']}"
                if len(body)+len(line)>1900:
                    body+=f"\n+ {len(batch)-idx} more in the agenda"
                    break
                body+=line
            msg=await broadcast(ch,"⏱️   Release reminder",body,BLUE,"Times adjust to your device   •   Check availability")
            mark(f"alert-{ts}",msg.id)
    except Exception as exc:
        print("Reminder issue",type(exc).__name__,flush=True)

@tasks.loop(minutes=30)
async def calendars():
    await bot.wait_until_ready()
    try:
        now=datetime.datetime.now(PACIFIC)
        if (now.hour==18 and getattr(bot,"evening_refresh",None)!=now.date()) or not getattr(bot,"calendar_checked",0) or time.time()-bot.calendar_checked>=10800:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=22)) as session:
                await asyncio.gather(*(refresh_calendar(session,src) for src in CALENDARS if not src.startswith(("Sneaker News","SN Jordan"))))
            load_monitor_skus()
            bot.calendar_checked=time.time()
            if now.hour==18:
                bot.evening_refresh=now.date()
        day=now.date()+datetime.timedelta(days=1)
        body=calendar_digest(day)
        print("Calendar tomorrow",len(body),flush=True)
        if now.hour>=18 and body and not db.execute("SELECT 1 FROM calendar_posts WHERE day=?",(day.isoformat(),)).fetchone():
            ch=bot.get_guild(server.id).get_channel_or_thread(int(os.environ["DEAL_CHANNEL_ID"]))
            await post_agenda(ch,day,body)
            db.execute("INSERT OR IGNORE INTO calendar_posts VALUES (?)",(day.isoformat(),))
    except Exception as exc:
        print("Calendar error",type(exc).__name__,flush=True)

from decimal import Decimal, InvalidOperation, ROUND_CEILING

db.execute("CREATE TABLE IF NOT EXISTS picks(uid INTEGER, day TEXT, sku TEXT, notify INTEGER DEFAULT 0, PRIMARY KEY(uid,day,sku))")
db.execute("CREATE TABLE IF NOT EXISTS recent_deals(id TEXT PRIMARY KEY, posted INTEGER, body TEXT)")

def deal_channel():
    guild=bot.get_guild(server.id)
    return guild.get_channel_or_thread(int(os.environ["DEAL_CHANNEL_ID"])) if guild else None

def member_access(i):
    ch=deal_channel()
    return bool(i.guild_id==server.id and ch and ch.permissions_for(i.user).view_channel and
                (not isinstance(ch,discord.Thread) or i.channel_id==ch.id))

def day_now():
    return datetime.datetime.now(PACIFIC).date()

def saved(uid):
    return {(d,s):n for d,s,n in db.execute("SELECT day,sku,notify FROM picks WHERE uid=? AND day>=?",(uid,day_now().isoformat()))}

def numbers(buy,sale,fee,tax,shipping):
    values=[Decimal(str(v).strip().replace("$","").replace("%","")) for v in (buy,sale,fee,tax,shipping)]
    if any(not v.is_finite() or v<0 or v>10000000 or v.as_tuple().exponent < -4 for v in values):
        raise ValueError
    buy,sale,fee,tax,shipping=values
    if not buy or fee>=100 or tax>100:
        raise ValueError
    cost=buy*(1+tax/100)
    keep=1-fee/100
    net=sale*keep-cost-shipping
    floor=((cost+shipping)/keep).quantize(Decimal(".01"),rounding=ROUND_CEILING)
    return net,net/cost*100,floor

class Profit(discord.ui.Modal,title="Check your margin"):
    def __init__(self,price=None):
        super().__init__(timeout=300)
        for label,default in [("Buy price before tax ($)",price),("Expected sale ($)",None),
                              ("Selling fees (%)",15),("Purchase tax (%)",8),("Total shipping and other costs ($)",10)]:
            self.add_item(discord.ui.TextInput(label=label,default=str(default) if default is not None else None,max_length=10))

    async def on_submit(self,i):
        try:
            net,roi,floor=numbers(*(field.value for field in self.children))
            result=f"**{net:+,.2f} USD**  ·  Estimated net\n\n**ROI**   {roi:+.1f}% on taxed cost\n**Break-even sale**   ${floor:,.2f}\n\nCheck your marketplace payout before buying."
        except (InvalidOperation,ValueError,OverflowError):
            result="Enter a positive buy price, fees under 100%, and nonnegative numbers. Use a decimal point and omit commas."
        await i.response.send_message(embed=panel("Profit calculator",result,(TEAL if net>=0 else CORAL) if result.startswith("**") else GOLD),ephemeral=True)

class PrivateView(discord.ui.View):
    async def interaction_check(self,i):
        if member_access(i):
            return True
        await i.response.send_message("Open this in the deals channel to access releases.",ephemeral=True)
        return False

    async def on_error(self,i,error,item):
        print("Member controls",type(error).__name__,flush=True)
        if not i.response.is_done():
            await i.response.send_message("That action didn’t finish. Reopen /drops to try again.",ephemeral=True)


# Source posts stay in Discord. Retain only jump targets and timestamps in memory.
from collections import deque
monitor_hits=deque(maxlen=2000)
monitor_seen={}
monitor_catalog={}
MONITOR_GROUPS={
    "nike monitors","adidas monitors","tcg monitors","footsites","boutique monitors",
    "shopify , shop , aio","collectibles monitors","raffle monitor","aio monitors",
}
GUIDES={"sneaker release guides","tcg & miscellaneous release guides"}
ROUTES={
    "Nike":["snkrs-us","nike-us","nike-restocks","footsites","finishline-jd","hibbett-new-release"],
    "Adidas":["confirmed-app","adidas-us","kith-us","shopify-filtered-us"],
    "One Piece":["one-piece-bandai","shopify-one-piece-us","target-us-onepiece-10plus","shopify-one-piece"],
    "Pokémon":["pokemon-center-us","target-us-pokemon","walmart-pokemon","best-buy-pokemon","shopify-pokemon-us","costco-pokemon","samsclub-pokemon"],
    "Other cards":["target-lorcana","dragonball-bandai","shopify-riftbound-us","target-early-monitor"],
    "Collectibles":["shopify-collectibles","shopify-filtered-us","shop-app"],
    "Vans":["vans","vans-jerry","pacsun","shopify-filtered-us"],
    "Sneakers":["shopify-filtered-us","kith-us","undefeated","feature","footsites","finishline-jd"]
}

def group_of(ch):
    return (getattr(ch,"category",None) and ch.category.name.casefold().strip()) or ""

def can_open(ch,member):
    for user in (member,ch.guild.me):
        p=ch.permissions_for(user)
        if not (p.view_channel and p.read_message_history):
            return False
    return True

def route_for(item):
    name=item["label"].casefold()
    if item["cards"]:
        return "One Piece"
    if "adidas" in name or "yeezy" in name:
        return "Adidas"
    if "vans" in name:
        return "Vans"
    if "nike.com/" in item["buy"] or re.search(r"\b(nike|jordan|lebron|kobe)\b",name):
        return "Nike"
    return "Sneakers"


GUIDE_ROOTS=tuple(int(v) for v in os.getenv("GUIDE_CHANNEL_IDS","").split(",") if v.isdigit())
guide_index={}
guide_ready=set()

def guide_root(ch):
    if not isinstance(ch,discord.TextChannel):
        return None
    if ch.id in GUIDE_ROOTS:
        return ch.id
    return ch.category_id if ch.category_id in GUIDE_ROOTS else None

def guide_channels(member):
    return [ch for ch in member.guild.text_channels if guide_root(ch) and can_open(ch,member)]

def index_guide(msg):
    ch=msg.channel
    if not guide_root(ch) or not can_open(ch,ch.guild.me) or msg.author.id==bot.user.id:
        return
    stamp=int(msg.created_at.timestamp())
    if stamp<time.time()-14*86400:
        return
    body=msg.content+" "+" ".join(json.dumps(e.to_dict(),ensure_ascii=False) for e in msg.embeds)
    codes=frozenset(sku for sku,rx in monitor_catalog.items() if rx.search(body))
    guide_index[msg.id]=(ch.id,stamp,codes)
    if len(guide_index)>5000:
        guide_index.pop(next(iter(guide_index)))

async def guide_message(message):
    if message.guild and message.guild.id==server.id and guide_root(message.channel):
        index_guide(message)

async def guide_raw_edit(payload):
    if payload.guild_id!=server.id:
        return
    ch=bot.get_channel(payload.channel_id)
    if not guide_root(ch) or not can_open(ch,ch.guild.me):
        return
    try:
        index_guide(await ch.fetch_message(payload.message_id))
    except discord.NotFound:
        guide_index.pop(payload.message_id,None)
    except discord.HTTPException:
        pass

async def guide_bulk_delete(payload):
    if payload.guild_id==server.id:
        for ident in payload.message_ids:
            guide_index.pop(ident,None)

@tasks.loop(minutes=15)
async def refresh_guides():
    await bot.wait_until_ready()
    guild=bot.get_guild(server.id)
    if not guild:
        return
    for _ in range(45):
        if getattr(bot,"calendar_checked",0):
            break
        await asyncio.sleep(1)
    load_monitor_skus()
    channels=guide_channels(guild.me)
    ids={ch.id for ch in channels}
    guide_ready.intersection_update(ids)
    cutoff=discord.utils.utcnow()-datetime.timedelta(days=14)
    for mid,(cid,ts,_) in list(guide_index.items()):
        if cid not in ids or ts<cutoff.timestamp():
            guide_index.pop(mid,None)
    for ch in channels:
        try:
            async for m in ch.history(limit=12 if ch.id in guide_ready else 50,after=cutoff,oldest_first=False):
                index_guide(m)
            guide_ready.add(ch.id)
        except discord.HTTPException:
            continue
    matches=sum(bool(codes) for _,_,codes in guide_index.values())
    print("Guide coverage",len(guide_ready),len(ids),"posts",len(guide_index),"code matches",matches,flush=True)

def guide_links(member,day,item):
    matches=[]
    for ch in guide_channels(member):
        mid=max((mid for mid,(cid,stamp,codes) in guide_index.items()
                 if cid==ch.id and item["sku"] in codes and stamp>time.time()-14*86400),default=None)
        if mid:
            matches.append((0,f"{ch.mention}  ·  [Matching post]({ch.jump_url}/{mid})"))
        elif related_guide(ch,day,item):
            matches.append((1,ch.mention))
    return [v for _,v in sorted(matches)[:4]]

def guide_directory(member):
    card=panel("📚  Release guides","Open a channel to read the team’s notes. Times show recent posts. Check current prices and availability before buying.",VIOLET,"Private view  •  Your channel permissions apply")
    channels=guide_channels(member)
    for root in GUIDE_ROOTS:
        group=[c for c in channels if guide_root(c)==root]
        if not group:
            continue
        recent={}
        for mid,(cid,stamp,_) in guide_index.items():
            recent[cid]=max(recent.get(cid,(0,0)),(stamp,mid))
        lines=[]
        for ch in sorted(group,key=lambda c:recent.get(c.id,(0,0)),reverse=True)[:12]:
            ts,mid=recent.get(ch.id,(0,0))
            line=ch.mention+(f"  ·  [Latest]({ch.jump_url}/{mid})  <t:{ts}:R>" if mid else "")
            if len("\n".join(lines+[line]))>960:
                break
            lines.append(line)
        if len(group)>len(lines):
            lines.append(f"+ {len(group)-len(lines)} more in this category")
        card.add_field(name=group[0].category.name[:200],value="\n".join(lines),inline=False)
    if not channels:
        card.description="No release guides are currently visible to you."
    return card


def related_guide(ch,day,item):
    if not guide_root(ch) or day.strftime("%m-%d") not in ch.name:
        return False
    def tokens(v):
        return set(re.findall("[a-z0-9]+",v.lower()))-{"nike","air","the","x","us","mens","wmns","retro","og","low","high","shoes"}
    name=tokens(item["label"])
    guide=tokens(ch.name.replace(day.strftime("%m-%d"),""))
    return len(name & guide)>=2 and len(name & guide)>=0.7*len(name) and bool({s for s in name & guide if len(s)>=4})

def monitors_for(guild,member,route):
    rank=ROUTES[route]
    return sorted((ch for ch in guild.text_channels if group_of(ch) in MONITOR_GROUPS
                   and ch.name.casefold() in rank and can_open(ch,member)),key=lambda ch:rank.index(ch.name.casefold()))

def load_monitor_skus():
    global monitor_catalog
    monitor_catalog={it["sku"]:re.compile(r"(?<![A-Z0-9])"+re.escape(it["sku"]).replace(r"\-",r"[\s-]?")+r"(?![A-Z0-9])",re.I)
                     for n in range(7) for it in calendar_digest(day_now()+datetime.timedelta(days=n))}

def index_monitor(m):
    if not (m.author.bot or m.webhook_id) or m.author.id==bot.user.id:
        return
    ts=int(m.created_at.timestamp())
    if time.time()-ts>86400:
        return
    text=m.content+" "+" ".join(json.dumps(e.to_dict(),ensure_ascii=False) for e in m.embeds)
    monitor_seen[m.channel.id]=max(ts,monitor_seen.get(m.channel.id,0))
    for sku,pattern in monitor_catalog.items():
        if pattern.search(text):
            monitor_hits.append((ts,sku,m.channel.id,m.id))

async def monitor_feed(message):
    if message.guild and message.guild.id==server.id and group_of(message.channel) in MONITOR_GROUPS:
        index_monitor(message)

async def monitor_edit(before,after):
    if after.guild and after.guild.id==server.id and group_of(after.channel) in MONITOR_GROUPS:
        remove_monitor_hits(after.id)
        index_monitor(after)

def remove_monitor_hits(ident):
    old=[h for h in monitor_hits if h[3]==ident]
    for hit in old:
        monitor_hits.remove(hit)

async def monitor_delete(payload):
    guide_index.pop(payload.message_id,None)
    if payload.guild_id==server.id:
        remove_monitor_hits(payload.message_id)

class MonitorMenu(PrivateView):
    def __init__(self,items):
        super().__init__(timeout=480)
        self.items=items
        if not items:
            self.remove_item(self.release)
        for idx,(day,it) in enumerate(items):
            self.release.add_option(label=short_name(it["label"])[:95],description=f"{day:%b %d} · {it['sku']}",value=str(idx))

    @discord.ui.select(placeholder="Match a release from this post",row=0)
    async def release(self,i,menu):
        day,it=self.items[int(menu.values[0])]
        await open_monitors(i,route_for(it),day,it)

    @discord.ui.select(placeholder="Browse monitor channels",row=1,options=[discord.SelectOption(label=key) for key in ROUTES])
    async def sources(self,i,menu):
        await open_monitors(i,menu.values[0])

def monitor_panel(member,route,day=None,item=None):
    guild=member.guild
    channels=monitors_for(guild,member,route)
    title=short_name(item["label"]) if item else route
    card=panel("📡   "+title,"",BLUE,"Private view  •  Check the original post for stock and sizes")
    if item:
        hits={}
        for ts,sku,cid,mid in sorted(monitor_hits,reverse=True):
            if sku!=item["sku"] or time.time()-ts>86400 or cid in hits:
                continue
            c=guild.get_channel(cid)
            if isinstance(c,discord.TextChannel) and group_of(c) in MONITOR_GROUPS and can_open(c,member):
                hits[cid]=f"[{discord.utils.escape_markdown(c.name)}]({c.jump_url}/{mid})  ·  <t:{ts}:R>"
            if len(hits)==4:
                break
        card.description=f"**{item['sku']}**   ·   {day:%b %d}   ·   {item['hour'] or 'Time pending'}"
        card.add_field(name="Matching alerts  ·  Last 24 hours",value="\n".join(hits.values()) or "No recent exact code match found. Stock is unknown.",inline=False)
        guides=guide_links(member,day,item)
        if guides:
            card.add_field(name="Related release guides",value="\n".join(guides[:3]),inline=False)
    links=[]
    for c in channels:
        stamp=monitor_seen.get(c.id)
        links.append(c.mention+(f"   ·   <t:{stamp}:R>" if stamp and time.time()-stamp<86400 else ""))
    card.add_field(name=route+" channels  ·  Latest activity",value="\n".join(links) or "No matching channels available to you.",inline=False)
    return card

async def open_monitors(i,route,day=None,item=None):
    await i.response.send_message(embed=monitor_panel(i.user,route,day,item),ephemeral=True)

def message_items(msg):
    keys=[(e.footer.text or "").split("   •")[0] for e in msg.embeds]
    lookup={it["sku"]:(day,it) for day in (day_now(),day_now()+datetime.timedelta(days=1)) for it in calendar_digest(day)}
    return [lookup[k] for k in keys if k in lookup]

@tasks.loop(count=1)
async def seed_monitors():
    await bot.wait_until_ready()
    guild=bot.get_guild(server.id)
    if not guild:
        return
    for _ in range(45):
        if getattr(bot,"calendar_checked",0):
            break
        await asyncio.sleep(1)
    load_monitor_skus()
    channels={c.id:c for route in ROUTES for c in monitors_for(guild,guild.me,route)}
    print("Monitor routes",len(channels),"codes",len(monitor_catalog),flush=True)
    for ch in channels.values():
        try:
            async for m in ch.history(limit=20,after=discord.utils.utcnow()-datetime.timedelta(days=1),oldest_first=False):
                index_monitor(m)
        except discord.HTTPException:
            continue
        await asyncio.sleep(.35)
    print("Monitor active",len(monitor_seen),"hits",len(monitor_hits),flush=True)


class Pick(PrivateView):
    @discord.ui.button(label="Monitors",emoji="📡",row=1,style=discord.ButtonStyle.primary)
    async def monitors(self,i,button):
        await open_monitors(i,route_for(self.item),self.day,self.item)

    @discord.ui.button(label="Release guides",emoji="📚",row=1)
    async def guides(self,i,button):
        await i.response.send_message(embed=guide_directory(i.user),ephemeral=True)

    def __init__(self,uid,day,item):
        super().__init__(timeout=600)
        self.day,self.item=day,item
        self.key=(uid,day.isoformat(),item["sku"])
        self.refresh()

    def refresh(self):
        flag=saved(self.key[0]).get(self.key[1:])
        self.save.label="Remove" if flag is not None else "Save"
        self.notify.label="Cancel DM" if flag else "Remind me"
        self.notify.disabled=not flag and (not self.item["ts"] or self.item["ts"]<=time.time()+900)

    @discord.ui.button(label="Save",style=discord.ButtonStyle.primary)
    async def save(self,i,button):
        if i.user.id!=self.key[0]:
            return
        if button.label=="Remove":
            db.execute("DELETE FROM picks WHERE uid=? AND day=? AND sku=?",self.key)
            note="Removed from your saved list. Any reminder was canceled."
        else:
            db.execute("INSERT OR IGNORE INTO picks(uid,day,sku) VALUES (?,?,?)",self.key)
            note="Saved. Find it under My picks in /drops."
        self.refresh()
        await i.response.edit_message(content=note,view=self)

    @discord.ui.button(label="Remind me",style=discord.ButtonStyle.success)
    async def notify(self,i,button):
        if i.user.id!=self.key[0]:
            return
        if button.label=="Cancel DM":
            db.execute("UPDATE picks SET notify=0 WHERE uid=? AND day=? AND sku=?",self.key)
            note="Reminder canceled. Your pick is still saved."
        elif not self.item["ts"] or self.item["ts"]<=time.time()+900:
            note="This release is too close or the time is unconfirmed."
        else:
            db.execute("INSERT OR REPLACE INTO picks VALUES (?,?,?,1)",self.key)
            note="Saved with a 15-minute DM reminder. Allow DMs from this server."
        self.refresh()
        await i.response.edit_message(content=note,view=self)

    @discord.ui.button(label="Calculate")
    async def calc(self,i,button):
        await i.response.send_modal(Profit(evaluate_drop(self.item)[2]))

class Browse(PrivateView):
    def __init__(self,uid,mode="Today",page=0):
        super().__init__(timeout=600)
        picks=saved(uid)
        rows=[]
        if mode=="Deals":
            rows=[(None,r[0]) for r in db.execute("SELECT body FROM recent_deals WHERE posted>? ORDER BY posted DESC LIMIT 100",(time.time()-86400,))]
        else:
            for offset in (range(7) if mode in ("My picks","TCG","Shoes") else [int(mode=="Tomorrow")]):
                day=day_now()+datetime.timedelta(days=offset)
                for item in calendar_digest(day):
                    key=(day.isoformat(),item["sku"])
                    if mode=="My picks" and key not in picks:
                        continue
                    if mode in ("Shoes","TCG") and item["cards"]!=(mode=="TCG"):
                        continue
                    rows.append((day,item))
        self.mode=mode
        self.page=min(page,max(0,(len(rows)-1)//25))
        self.rows=rows[self.page*25:self.page*25+25]
        self.back.disabled=self.page==0
        self.more.disabled=(self.page+1)*25>=len(rows)
        self.count=len(rows)
        for opt in self.filter.options:
            opt.default=opt.value==mode
        if not rows:
            self.remove_item(self.choose)
        for j,(d,item) in enumerate(self.rows):
            if d is None:
                title=item.split("\n")[0].strip("*")
                desc="Check current stock before buying"
            else:
                status=picks.get((d.isoformat(),item["sku"]))
                title=item["label"]
                desc=f"{d:%a %b %d} · {item['hour'] or 'Time TBD'} · {item['sku']}"
                if status is not None:
                    desc+=" · DM on" if status else " · Saved"
            self.choose.add_option(label=short_name(title)[:100],emoji=("🃏" if item["cards"] else "👟") if d else "🏷️",description=desc[:100],value=str(j))

    def summary(self):
        title=f"{SYMBOLS[self.mode]}   {self.mode}   ·   {self.count}"
        text=self.caption().split("\n",1)[1]
        if self.rows:
            lines=[]
            for d,item in self.rows[:4]:
                if d:
                    title_line=short_name(item["label"])
                    lines.append(f"**{title_line}**\n{d:%b %d}  ·  {item['hour'] or 'Time pending'}  ·  {item['sku']}")
                else:
                    lines.append(item.split("\n")[0])
            text="\n\n".join(lines)+"\n\n"+("+"+str(len(self.rows)-4)+" more  ·  " if len(self.rows)>4 else "")+"Select a product below."
        return panel(title,text,VIOLET if self.mode=="My picks" else BLUE,
                     f"Pacific time  •  Page {self.page+1} of {max(1,(self.count+24)//25)}  •  Only you")
    def caption(self):
        title=f"**{self.mode}** · {self.count} results · Pacific time"
        if self.count:
            return title+f"\nPage {self.page+1} of {(self.count+24)//25} · Choose an item below."
        return title+"\n"+{"My picks":"Select a release and tap Save to keep it here until its date passes.",
            "Deals":"No new shoe, TCG or NeeDoh deals posted in the past 24 hours."}.get(self.mode,"No confirmed listings here yet. Try another filter.")

    @discord.ui.select(placeholder="Filter releases",options=[discord.SelectOption(label=k,value=k,description=v,emoji=SYMBOLS[k]) for k,v in [
        ("Today","Today’s calendar"),("Tomorrow","Next day’s releases"),("Shoes","Seven days of footwear"),
        ("TCG","Seven days of card releases"),("Deals","Recent shoes, cards and NeeDoh"),("My picks","Saved releases and reminders")]],row=0)
    async def filter(self,i,menu):
        await change_page(i,menu.values[0],0)

    @discord.ui.select(placeholder="Choose a product",row=1)
    async def choose(self,i,menu):
        day,item=self.rows[int(menu.values[0])]
        if day is None:
            return await i.response.send_message(embed=panel("Deal watch",item,TEAL,ASSUMPTIONS),ephemeral=True)
        view=Pick(i.user.id,day,item)
        note="Remind me sends a DM 15 minutes before release. Saved picks expire after release day."
        if view.notify.disabled:
            note+=" Reminders need a confirmed time over 15 minutes away."
        card=build_card(item,day)
        links=guide_links(i.user,day,item)
        if links:
            card.add_field(name="📚  Related team guides",value="\n".join(links),inline=False)
        await i.response.send_message(note,embed=card,view=view,ephemeral=True)

    @discord.ui.button(label="Previous",row=2)
    async def back(self,i,button):
        await change_page(i,self.mode,self.page-1)

    @discord.ui.button(label="Next",row=2)
    async def more(self,i,button):
        await change_page(i,self.mode,self.page+1)

    @discord.ui.button(label="Profit",row=2,style=discord.ButtonStyle.primary)
    async def calc(self,i,button):
        await i.response.send_modal(Profit())

async def change_page(i,mode,page):
    view=Browse(i.user.id,mode,page)
    await i.response.edit_message(embed=view.summary(),view=view)

async def show_browser(i,mode):
    view=Browse(i.user.id,mode)
    await i.response.send_message(embed=view.summary(),view=view,ephemeral=True)


def question_words(value):
    import unicodedata
    value=unicodedata.normalize("NFKD",value.casefold()).encode("ascii","ignore").decode()
    return re.findall(r"[a-z0-9]+",value)

def question_matches(q):
    tokens=set(question_words(q))
    skip=set("i me a an and the for to of at on is are do does it that any from my in with when where what whats which how can you buy cop price retail resale time release releases drop drops dropping tomorrow today guide guides monitor monitors stock profit available link size sizes worth s".split())
    words=tokens-skip
    if not words:
        return []
    phrase=" ".join(question_words(q))
    matches=[]
    for offset in range(7):
        day=day_now()+datetime.timedelta(days=offset)
        if "today" in tokens and offset or "tomorrow" in tokens and offset!=1:
            continue
        for item in calendar_digest(day):
            sku=item["sku"].lower().replace("-","")
            title=set(question_words(item["label"]))-skip
            hits=words & title
            direct=bool(re.search(r"\b"+re.escape(item["sku"].lower()).replace(r"\-",r" ?")+r"\b",phrase))
            if not direct and (not any(len(w)>=3 for w in hits) or len(hits)/len(words)<.5):
                continue
            score=(direct,len(hits),-len(title-hits))
            matches.append((score,day,item))
    if any(row[0][0] for row in matches):
        matches=[row for row in matches if row[0][0]]
    return [(d,it) for score,d,it in sorted(matches,key=lambda row:row[0],reverse=True)]

async def answer_question(i,question):
    send=i.response.send_message
    if not member_access(i):
        return await send("You need access to the deals channel to use Ask.",ephemeral=True)
    words=set(question_words(question))
    monitors=words & {"monitor","monitors","alerts","restocks","restock"}
    guides=words & {"guide","guides"}
    matches=question_matches(question)
    if matches:
        d,it=matches[0]
        if monitors and len(matches)==1:
            return await open_monitors(i,route_for(it),d,it)
        if len(matches)>1:
            return await send("Choose the release you meant to see prices, times and links.",
                              view=AnswerSelect(matches[:25]),ephemeral=True)
        return await answer_item(i,d,it)
    if guides:
        return await send(embed=guide_directory(i.user),ephemeral=True)
    if monitors:
        for name in ROUTES:
            if set(question_words(name))<=words:
                return await open_monitors(i,name)
        return await send("Choose a category to see the monitors you can access.",view=MonitorMenu([]),ephemeral=True)
    if words & {"remind","reminders","reminder","save","saved","picks","cancel"}:
        return await send("Select a release and tap **Save** or **Remind me** for a DM about 15 minutes before a timed drop. Open **My picks** to remove it or cancel a reminder.",view=Hub(),ephemeral=True)
    if words & {"calculate","profit","roi","fees","calculator","breakeven","margin"}:
        return await send("Tap **Profit** to enter your costs and expected sale price. I’ll estimate your net, ROI and break-even price privately.",view=Hub(),ephemeral=True)
    if words & {"ratings","monitoring","pass","mean","means","risk"}:
        return await send("🟢 **COP** • Recent size bid clears $20 estimated net.\n🟡 **MONITOR** • Limited data or uncertain margin.\n🔴 **PASS** • Estimated net is zero or less.\n\nCheck actual payouts before buying.",ephemeral=True)
    if words & {"needoh","doh","deals","deal"}:
        return await show_browser(i,"Deals")
    if words & {"tomorrow","today","drops","dropping","releases","shoes","sneakers","cards","tcg"}:
        mode=next((mode for word,mode in [("tomorrow","Tomorrow"),("today","Today"),("tcg","TCG"),("cards","TCG"),("shoes","Shoes"),("sneakers","Shoes")] if word in words),"Today")
        return await show_browser(i,mode)
    await send("I couldn’t match that to the next seven days of releases or a help topic. Try a style code, “What drops tomorrow?” or “Where are the Pokémon monitors?” For staff help, use /ticket.",ephemeral=True)

async def answer_item(i,day,item):
    card=build_card(item,day)
    links=guide_links(i.user,day,item)
    if links:
        card.add_field(name="Related team guides",value="\n".join(links),inline=False)
    await i.response.send_message(embed=card,view=Pick(i.user.id,day,item),ephemeral=True)

class AnswerSelect(PrivateView):
    def __init__(self,matches):
        super().__init__(timeout=480)
        self.matches=matches
        for idx,(day,item) in enumerate(matches):
            self.pick.add_option(label=short_name(item["label"])[:95],description=f"{item['sku']} · {day:%b %d} · {item['hour'] or 'Time pending'}",value=str(idx))

    @discord.ui.select(placeholder="Choose a release")
    async def pick(self,i,menu):
        await answer_item(i,*self.matches[int(menu.values[0])])


mention_times={}

class PrivateAnswer(discord.ui.View):
    def __init__(self,user_id,question):
        super().__init__(timeout=300)
        self.user_id=user_id
        self.question=question

    @discord.ui.button(label="View private answer",emoji="💬",style=discord.ButtonStyle.primary)
    async def open_answer(self,i,button):
        if i.user.id!=self.user_id:
            return await i.response.send_message("Mention me with your own question to get a private answer.",ephemeral=True)
        await answer_question(i,self.question)

async def mention_answer(m):
    if not m.guild or m.guild.id!=server.id or not bot.user:
        return False
    tag=re.compile(fr"<@!?{bot.user.id}>")
    if not tag.search(m.content):
        return False
    perms=m.channel.permissions_for(m.guild.me)
    if not perms.view_channel or not (perms.send_messages_in_threads if isinstance(m.channel,discord.Thread) else perms.send_messages):
        return True
    now=time.monotonic()
    if now-mention_times.get(m.author.id,-100)<5:
        return True
    mention_times[m.author.id]=now
    if len(mention_times)>1000:
        for uid,t in list(mention_times.items()):
            if now-t>60:
                mention_times.pop(uid,None)
    question=tag.sub(" ",m.content).strip()[:250]
    words=set(question_words(question))
    view=None
    card=None
    if not words or words<={"hi","hello","hey","help","yo","there","thanks","you","thank"}:
        reply="Hey! Ask me about a product, release time, or resale costs. Try **What drops tomorrow?** or **Where are the Pokémon monitors?**"
    elif words & {"reminder","reminders","remind","save","saved","cancel"}:
        reply="Use **/drops** to select a release. **Save** keeps it through release day. **Remind me** sends a DM about 15 minutes before the drop. Cancel under **My picks**."
    elif words & {"ticket","support"}:
        reply="Use **/ticket** to open a support channel with the server team."
    elif words & {"roi","calculator","fees","profit","margin"} and not question_matches(question):
        reply="Net profit is your sale price minus marketplace fees, purchase cost, tax and shipping. Open **/drops → Profit** for a private estimate."
    else:
        matches=question_matches(question)
        shared=m.channel.id==int(os.environ["DEAL_CHANNEL_ID"])
        sensitive=words & {"monitor","monitors","guide","guides","alerts","restock","restocks","picks"}
        if shared and len(matches)==1 and not sensitive and perms.embed_links:
            day,it=matches[0]
            card=build_card(it,day)
            reply=None
        elif shared and not sensitive and not matches and words & {"today","tomorrow"}:
            day=day_now()+datetime.timedelta(days=int("tomorrow" in words))
            entries=calendar_digest(day)
            reply=f"**{day:%A, %b %d}** · {len(entries)} scheduled releases (Pacific time)."
            if entries:
                reply+="\n"+"\n".join(f"• {it['label']} · {it['hour'] or 'Time TBD'}" for it in entries[:4])
        elif matches or sensitive or words & {"today","tomorrow","shoes","tcg","cards","deals","needoh","drops","releases","sneakers","dropping","ratings","pass","doh"}:
            reply="Open your answer below within five minutes. Only you can see the details."
        else:
            reply="I can look up upcoming releases, prices, guides and monitors. Try a product name or style code. For other questions, use **/ticket**."
        if reply is None or matches or sensitive or words & {"today","tomorrow","shoes","tcg","cards","deals","needoh","drops","releases","sneakers","dropping","ratings","pass","doh"}:
            view=PrivateAnswer(m.author.id,question)
    try:
        await m.channel.send(content=reply,embed=card,view=view,allowed_mentions=discord.AllowedMentions.none(),
                             reference=m.to_reference(fail_if_not_exists=False) if perms.read_message_history else None,
                             silent=True)
    except discord.HTTPException as exc:
        print("Mention reply unavailable",exc.status,flush=True)
    return True


class Question(discord.ui.Modal,title="Ask about a release"):
    question=discord.ui.TextInput(label="What would you like to know?",placeholder="What drops tomorrow?",max_length=250,style=discord.TextStyle.paragraph)
    async def on_submit(self,i):
        await answer_question(i,self.question.value)

@command("Ask privately about releases, prices, monitors or server guides",public=True)
@ac.checks.cooldown(6,30)
async def ask(i,question:ac.Range[str,1,250]):
    await answer_question(i,question)

class Hub(PrivateView):
    @discord.ui.button(label="Ask",emoji="💬",custom_id="resale:ask",row=2,style=discord.ButtonStyle.primary)
    async def question_button(self,i,button):
        await i.response.send_modal(Question())

    @discord.ui.button(label="Release guides",emoji="📚",custom_id="resale:guides",row=2,style=discord.ButtonStyle.primary)
    async def guides(self,i,button):
        await i.response.send_message(embed=guide_directory(i.user),ephemeral=True)

    @discord.ui.button(label="Monitors",emoji="📡",custom_id="resale:monitors",row=2,style=discord.ButtonStyle.success)
    async def monitors(self,i,button):
        items=message_items(i.message)
        line="Pick a release to look for exact product codes and related guides. " if items else ""
        await i.response.send_message(embed=panel("📡   Release monitors",line+"Browse a category to open its channels. Times show recent activity, not confirmed stock.",BLUE,"Only channels you can access are shown"),view=MonitorMenu(items),ephemeral=True)

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Today",emoji="☀️",custom_id="resale:today",style=discord.ButtonStyle.primary)
    async def today(self,i,button):
        await show_browser(i,"Today")

    @discord.ui.button(label="Tomorrow",emoji="📅",custom_id="resale:tomorrow",style=discord.ButtonStyle.primary)
    async def tomorrow(self,i,button):
        await show_browser(i,"Tomorrow")

    @discord.ui.button(label="My picks",emoji="⭐",custom_id="resale:saved")
    async def picks(self,i,button):
        await show_browser(i,"My picks")

    @discord.ui.button(label="Deals",emoji="🏷️",custom_id="resale:deals",row=1)
    async def deals(self,i,button):
        await show_browser(i,"Deals")

    @discord.ui.button(label="Profit",emoji="🧮",custom_id="resale:calc",row=1)
    async def calc(self,i,button):
        await i.response.send_modal(Profit())

    @discord.ui.button(label="Guide",emoji="❔",custom_id="resale:help",row=1)
    async def guide(self,i,button):
        card=panel("How to use the release calendar","Choose **Today** or **Tomorrow**, then select a product. Use **Deals** for shoes, cards and NeeDoh.",BLUE,"Open /drops anytime  •  /ticket for support")
        card.add_field(name="📡 Monitors",value="Select a release for recent code matches and related guides, or browse by category.",inline=False)
        card.add_field(name="Your watchlist",value="Tap **Save** to keep an item through release day. **Remind me** adds a private 15-minute alert. Manage both in **My picks**.",inline=False)
        card.add_field(name="Reading the colors",value="🟢 **COP**   Recent bid clears $20 estimated net\n🟡 **MONITOR**   Thin margin or limited data\n🔴 **PASS**   Estimated net is zero or less",inline=False)
        card.add_field(name="Before you buy",value=ASSUMPTIONS+"\nVerify stock, size and payout. Use **Profit** for your own costs.",inline=False)
        await i.response.send_message(embed=card,ephemeral=True)

@command("Browse drops, save releases, set DM reminders and check margins privately",public=True)
async def drops(i):
    if not member_access(i):
        return await i.response.send_message("Open /drops inside the deals channel.",ephemeral=True)
    await show_browser(i,"Today")
@tasks.loop(seconds=45)
async def member_alerts():
    await bot.wait_until_ready()
    try:
        ch=deal_channel()
        if not ch:
            return
        today=day_now()
        db.execute("DELETE FROM picks WHERE day<?",(today.isoformat(),))
        db.execute("DELETE FROM recent_deals WHERE posted<?",(time.time()-86400,))
        pending={}
        for day in (today,today+datetime.timedelta(days=1)):
            for item in calendar_digest(day):
                if not item["ts"] or not 0<item["ts"]-time.time()<=900:
                    continue
                for uid, in db.execute("SELECT uid FROM picks WHERE day=? AND sku=? AND notify=1",(day.isoformat(),item["sku"])):
                    pending.setdefault(uid,[]).append((day.isoformat(),item))
        for uid,rows in pending.items():
            try:
                member=ch.guild.get_member(uid) or await ch.guild.fetch_member(uid)
                if not ch.permissions_for(member).view_channel:
                    db.execute("DELETE FROM picks WHERE uid=?",(uid,))
                    continue
                lines=[]
                for date,item in rows:
                    if item["ts"]<=time.time():
                        continue
                    if db.execute("UPDATE picks SET notify=0 WHERE uid=? AND day=? AND sku=? AND notify=1",(uid,date,item["sku"])).rowcount:
                        lines.append(f"• {item['label']} · {item['sku']} · <t:{item['ts']}:R>")
                if lines:
                    body="**Your saved drops**\n"+"\n".join(lines)
                    await member.send(embed=panel("⭐   Saved releases",body.split("\n",1)[1][:1800]+f"\n\n[Open deals →]({ch.jump_url})",VIOLET))
            except (discord.Forbidden,discord.NotFound):
                db.executemany("UPDATE picks SET notify=0 WHERE uid=? AND day=? AND sku=?",[(uid,d,it["sku"]) for d,it in rows])
    except Exception as exc:
        print("Member alert issue",type(exc).__name__,flush=True)

@tasks.loop(count=1)
async def install_controls():
    await bot.wait_until_ready()
    ch=deal_channel()
    if not ch or not ch.permissions_for(ch.guild.me).embed_links:
        return
    for _ in range(45):
        if getattr(bot,"calendar_checked",0):
            break
        await asyncio.sleep(1)
    for day in (day_now(),day_now()+datetime.timedelta(days=1)):
        lookup={item["sku"]:item for item in calendar_digest(day)}
        keys=db.execute("SELECT v FROM briefing_state WHERE k LIKE 'cards-' || ? || '-%' LIMIT 12",(day.isoformat(),)).fetchall()
        for key, in keys:
            ident=int(key)
            flag=f"ask1-{ident}"
            if state(flag):
                continue
            try:
                msg=await ch.fetch_message(ident)
                if msg.author.id!=bot.user.id or not msg.embeds:
                    continue
                cards=msg.embeds
                updated=await msg.edit(view=Hub())
                if any(getattr(b,"custom_id",None)=="resale:ask" for row in updated.components for b in row.children):
                    mark(flag,1)
                    print("Ask button",len(cards),sum(bool(c.thumbnail.url) for c in updated.embeds),msg.jump_url,flush=True)
            except discord.HTTPException as exc:
                print("Member layout issue",exc.status,flush=True)

import io
from PIL import Image, ImageDraw, ImageFont

db.execute("CREATE TABLE IF NOT EXISTS social(k TEXT PRIMARY KEY, data TEXT)")
def social_get(k):
    row=db.execute("SELECT data FROM social WHERE k=?",(str(k),)).fetchone()
    return json.loads(row[0]) if row else None

def social_save(k,data):
    db.execute("INSERT OR REPLACE INTO social VALUES(?,?)",(str(k),json.dumps(data)))

def artwork(d):
    files=[]
    for h,name in [(1350,"feed"),(1920,"story")]:
        im=Image.linear_gradient("L").resize((1080,h)).convert("RGB")
        from PIL import ImageOps
        im=ImageOps.colorize(im.convert("L"),"#245d9d","#04112d")
        p=ImageDraw.Draw(im)
        y=h//2
        lime="#caff42"
        for w in (420,290,115):
            p.ellipse((540-w,y-420,540+w,y+420),outline="#34649b",width=4)
        def line(t,a,size,col="white"):
            t=t.upper()
            while True:
                f=ImageFont.load_default(size=size)
                if p.textlength(t,font=f)<950 or size<=12: break
                size-=2
            p.text((540,y+a),t,font=f,anchor="mm",fill=col,stroke_width=size//40)
        line("A T L A S    /    LOS ANGELES",-486,38)
        p.rounded_rectangle((232,y-393,848,y-306),43,lime)
        line(d["tag"],-348,40,"#071b39")
        t=d["title"]
        cut=min((i for i,c in enumerate(t) if c==" "),key=lambda i:abs(i-len(t)/2),default=len(t))
        if len(t)>15 and cut<len(t):
            line(t[:cut],-162,106)
            line(t[cut+1:],-46,106)
        else: line(t,-106,116)
        line(d["fact"],110,78,lime)
        line(d["hook"],260,46)
        p.line((80,y+383,1000,y+383),fill="#6493bf",width=3)
        line("@ATLAS.LOSANGELES    /    JOIN VIA BIO",465,36)
        buf=io.BytesIO()
        im.save(buf,"PNG")
        buf.seek(0)
        files.append(discord.File(buf,filename=name+".png"))
    return files

def social_card(d):
    e=discord.Embed(title=d["status"]+"  /  "+d["title"],description=d["caption"],color=0x2969be)
    e.add_field(name="Reel • 12 seconds",value=f'0–3s   {d["hook"]}\n3–8s   Show {d["title"]} and overlay “{d["fact"]}”.\n8–12s   Show the fee breakdown or release guide with private details hidden. End on Join Atlas via bio.',inline=False)
    e.add_field(name="Story poll",value="Would you buy?   •   Cop / Pass",inline=False)
    e.add_field(name="Private review",value=d["source"]+"\nCheck price, timing and availability before sharing.",inline=False)
    e.set_footer(text="Feed + Story attached  •  Approval does not publish")
    return e

social_lock=asyncio.Lock()
async def revise(i,action,version=None,values=None):
    await i.response.defer()
    async with social_lock:
        d=social_get(i.message.id)
        if i.user.id!=owner or not d or d["status"]!="DRAFT" or (version is not None and version!=d["v"]):
            return await i.followup.send("Draft changed or unavailable.",ephemeral=True)
        d["v"]+=1
        if values:
            d.update(values)
        elif action=="Regenerate":
            d["hook"]=["Cop or pass?","Worth the checkout?","What would you pay?"][d["v"]%3]
            d["caption"]=d["hook"]+"\n"+d["body"]
        else:
            d["status"]="READY" if action=="Approve" else "REJECTED"
        active=d["status"]=="DRAFT"
        extra={"attachments":await asyncio.to_thread(artwork,d)} if active else {}
        await i.message.edit(embed=social_card(d),view=Studio() if active else None,**extra)
        social_save(i.message.id,d)

class CopyEdit(discord.ui.Modal,title="Edit Atlas draft"):
    def __init__(self,d):
        super().__init__()
        self.version=d["v"]
        self.fields={}
        for k,n in [("title",72),("fact",55),("hook",54),("caption",1500)]:
            box=discord.ui.TextInput(label=k.title(),default=d[k],max_length=n,style=discord.TextStyle.paragraph if k=="caption" else discord.TextStyle.short)
            self.add_item(box)
            self.fields[k]=box
    async def on_submit(self,i):
        await revise(i,"Edit",self.version,{k:v.value for k,v in self.fields.items()})

class Studio(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for name,style in [("Approve",3),("Edit",1),("Regenerate",2),("Reject",4)]:
            b=discord.ui.Button(label=name,style=discord.ButtonStyle(style),custom_id="atlasstudio:"+name)
            b.callback=self.click
            self.add_item(b)
    async def click(self,i):
        if i.user.id!=owner:
            return await i.response.send_message("Owner only.",ephemeral=True)
        action=i.data["custom_id"].split(":")[-1]
        if action=="Edit":
            return await i.response.send_modal(CopyEdit(social_get(i.message.id)))
        await revise(i,action)

async def studio_channel(g):
    key="studio-"+str(g.id)
    cid=social_get(key)
    if cid:
        ch=g.get_channel(cid)
        if ch and ch.overwrites_for(g.default_role).view_channel is False and all(o.view_channel!=True or u.id in (owner,g.me.id) for u,o in ch.overwrites.items()):
            return ch
    elif g.me.guild_permissions.manage_channels:
        try:
            user=await g.fetch_member(owner)
            allow=discord.PermissionOverwrite(view_channel=True,send_messages=True,attach_files=True,embed_links=True,read_message_history=True)
            ch=await g.create_text_channel("atlas-social",overwrites={g.default_role:discord.PermissionOverwrite(view_channel=False),g.me:allow,user:allow},reason="Private Instagram draft review")
            social_save(key,ch.id)
            return ch
        except discord.HTTPException as ex:
            print("Studio channel unavailable",ex.code,flush=True)
    return await (await bot.fetch_user(owner)).create_dm()

async def draft(ch,key,title,tag,fact,body,source):
    if social_get(key): return
    hook="Cop or pass?"
    body+= "\n\nJoin Atlas through the link in bio. @atlas.losangeles"
    d=dict(title=title,tag=tag,fact=fact,body=body,hook=hook,caption=hook+"\n"+body,source=source,status="DRAFT",v=0)
    m=await ch.send(embed=social_card(d),files=await asyncio.to_thread(artwork,d),view=Studio())
    social_save(m.id,d)
    social_save(key,m.id)
    print("Studio delivered",ch.type.name,ch.id,m.id,flush=True)

@tasks.loop(minutes=10)
async def studio_tick():
    await bot.wait_until_ready()
    try:
        g=bot.get_guild(server.id)
        if not g: return
        ch=await studio_channel(g)
        await draft(ch,"sample-v1","$60 in. $112 out.","FLIP MATH","$20.40 NET","What’s left on a $112 sale? In this example, subtract $60 retail, $4.80 tax, $16.80 selling fees and $10 shipping. You keep $20.40 before other expenses. Save this for your next flip. #Reselling","Illustrative only • free inbound shipping")
        day=day_now()+datetime.timedelta(days=1)
        key="agenda-"+day.isoformat()
        if not social_get(key):
            picks=[(evaluate_drop(it),it) for it in calendar_digest(day)]
            picks=[p for p in picks if p[0][0]!="PASS"]
            if picks:
                (rating,rank,price,q,metrics),it=max(picks,key=lambda p:p[0][1])
                title=it["label"].replace(chr(92),"")
                fact=day.strftime("%b %d")+(f"  /  ${price:g} retail" if price else "")
                await draft(ch,key,title,"RELEASE WATCH",fact,f"{title} • {fact}. Check recent sold prices and fees before checkout. Would you go for this one?",it["url"][:600]+"\n"+metrics+" • "+ASSUMPTIONS)
        for channel,stamp,codes in sorted(guide_index.copy().values(),key=lambda r:r[1],reverse=True):
            c=g.get_channel(channel)
            if not c or not guide_root(c) or not time.time()-86400<stamp<=time.time(): continue
            title=c.name.replace("-"," ")[:68]
            if not re.search(r"nee\s*doh|pok[eé]mon|one piece|tcg|jordan|nike|dunk|kobe|new balance|adidas|vans|sneaker",title,re.I): continue
            k=f"guide-draft-{channel}-{day_now()}"
            if social_get(k): continue
            await draft(ch,k,title,"ATLAS WATCH","RELEASE GUIDE",f"Watching {title}? Check the Atlas guide for release details. What’s your target price?",c.jump_url)
            break
    except Exception:
        logging.exception("Studio failed")


TICKET_CATEGORIES=(1481516200939884715,1481514297812189204,1450693440030380115,
                   1583005194747117568,1493376327493881866)

def ticket_inventory(g):
    groups=[]
    for cid in TICKET_CATEGORIES:
        cat=g.get_channel(cid)
        if isinstance(cat,discord.CategoryChannel):
            rows=[c for c in cat.text_channels if c.permissions_for(g.me).view_channel]
            groups.append((cat,rows))
            print("Atlas ticket scan",cid,"visible",len(rows),"selectable",sum(ticket_ok(c,None) for c in rows),"manage",sum(c.permissions_for(g.me).manage_channels for c in rows),"ticket prefix",sum(c.name.startswith("ticket-") for c in rows),"closed prefix",sum(c.name.startswith("closed-") for c in rows),flush=True)
        else:
            print("Atlas ticket scan",cid,"missing or wrong type",flush=True)
    return groups

def ticket_admin(i):
    return i.guild_id==server.id and i.user.id==owner and i.user.guild_permissions.administrator

def ticket_ok(c,here):
    return (isinstance(c,discord.TextChannel) and c.guild.id==server.id
            and c.category_id in TICKET_CATEGORIES and c.id!=here and not c.is_news()
            and not c.permissions_for(c.guild.default_role).view_channel
            and c.permissions_for(c.guild.me).manage_channels and c.permissions_for(c.guild.me).view_channel
            and not re.search(r"closed|archiv|panel|transcript|welcome|rules|logs|create-ticket|open-ticket|staff|announcement",c.name,re.I))

class TicketConfirm(discord.ui.Modal,title="Permanently delete selected channels"):
    answer=discord.ui.TextInput(label="Type the exact confirmation shown",max_length=30)
    def __init__(self,rows):
        super().__init__(timeout=120)
        self.rows=rows
        self.answer.placeholder=f"DELETE {len(rows)}"
    async def on_submit(self,i):
        if not ticket_admin(i) or self.answer.value!=f"DELETE {len(self.rows)}":
            return await i.response.send_message("Cancelled.",ephemeral=True)
        await i.response.defer(ephemeral=True,thinking=True)
        done=0
        for cid,cat,name,last in self.rows:
            try:
                ch=await i.guild.fetch_channel(cid)
                if not ticket_ok(ch,i.channel_id) or (ch.category_id,ch.name,ch.last_message_id)!=(cat,name,last):
                    continue
                await ch.delete(reason=f"Atlas ticket cleanup explicitly confirmed by {i.user.id}")
                done+=1
            except discord.HTTPException:
                continue
        await i.followup.send(f"Deleted {done}. Changed, inaccessible or failed {len(self.rows)-done}.",ephemeral=True)

class TicketNumbers(discord.ui.Modal,title="Choose tickets on this page"):
    numbers=discord.ui.TextInput(label="Row numbers or ALL for this page",placeholder="1, 3, 5 or all",max_length=120)
    def __init__(self,page):
        super().__init__(timeout=180)
        self.page=page
    async def on_submit(self,i):
        if self.numbers.value.strip().casefold()=="all":
            return await self.page.preview(i,list(self.page.by_number.values()))
        try:
            nums=list(dict.fromkeys(int(x.strip()) for x in self.numbers.value.split(",")))
            rows=[self.page.by_number[n] for n in nums]
        except (ValueError,KeyError):
            return await i.response.send_message("Use only unlocked numbers on this page, separated by commas.",ephemeral=True)
        await self.page.preview(i,rows)

class TicketPick(discord.ui.View):
    def __init__(self,channels,page):
        super().__init__(timeout=600)
        self.rows={str(c.id):(c.id,c.category_id,c.name,c.last_message_id) for c in channels}
        select=discord.ui.Select(placeholder="Select verified open tickets only",max_values=len(channels),
            options=[discord.SelectOption(label=c.name,value=str(c.id),description=str(c.id)) for c in channels])
        self.by_number={n:self.rows[str(c.id)] for n,c in enumerate(page,1) if str(c.id) in self.rows}
        async def preview(i):
            await self.preview(i,[self.rows[k] for k in select.values])
        select.callback=preview
        self.add_item(select)

    @discord.ui.button(label="Choose by number",style=discord.ButtonStyle.primary,row=1)
    async def manual(self,i,button):
        if ticket_admin(i): await i.response.send_modal(TicketNumbers(self))

    @discord.ui.button(label="All on this page",style=discord.ButtonStyle.secondary,row=1)
    async def all_on_page(self,i,button):
        await self.preview(i,list(self.by_number.values()))

    async def preview(self,i,rows):
            if not ticket_admin(i): return await i.response.send_message("Owner admin only.",ephemeral=True)
            view=discord.ui.View(timeout=120)
            button=discord.ui.Button(label="Review permanent deletion",style=discord.ButtonStyle.danger)
            async def confirm(j):
                if ticket_admin(j): await j.response.send_modal(TicketConfirm(rows))
            button.callback=confirm
            view.add_item(button)
            await i.response.send_message(f"**{len(rows)} channels** • permanent deletion, no transcripts. This bypasses ticket bot records.\n"+" ".join(f"<#{r[0]}>" for r in rows),view=view,ephemeral=True)

@command("Private ticket inventory and manual cleanup for five categories")
@ac.default_permissions(administrator=True)
async def tickets(i):
    if not ticket_admin(i):
        return await i.response.send_message("Owner admin only.",ephemeral=True)
    await i.response.defer(ephemeral=True,thinking=True)
    groups=ticket_inventory(i.guild)
    await i.followup.send("**Ticket review** • Visible text channels only. Verify open status manually. 🔒 means excluded from selection.\n"+"\n".join(f"{cat.name} — {len(rows)}" for cat,rows in groups)+f"\nMissing categories {5-len(groups)}",ephemeral=True)
    for cat,rows in groups:
        for n in range(0,len(rows),25):
            page=rows[n:n+25]
            eligible=[c for c in page if ticket_ok(c,i.channel_id)]
            opts={"view":TicketPick(eligible,page)} if eligible else {}
            await i.followup.send(f"**{cat.name}**\n"+f"Page {n//25+1} • All selects every unlocked channel here. Check for non-tickets.\n"+"\n".join(f"{j}. "+("" if c in eligible else "🔒")+c.mention for j,c in enumerate(page,1)),ephemeral=True,**opts)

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
        for name in [*usage,"drops","ask","tickets"]:
            tree.add_command(globals()[name], guild=server)
        tree.error(failed)
        bot.run(os.environ["DISCORD_TOKEN"])

