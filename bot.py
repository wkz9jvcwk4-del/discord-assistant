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
        calendars.start()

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
                f"Sell for ~${target:,} to net $20 · [Deal]({url}) · [Sold comps]({sold})")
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
    body, selected = header, []
    async def publish():
        msg = await ch.send(body, suppress_embeds=True, silent=True, allowed_mentions=discord.AllowedMentions.none())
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
            rows=list(records(src,await resp.text(errors="replace")))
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
        entry=(f"**{label} · {sku}**\n"
               f"• Release time — {hour or 'TBD'}\n"
               f"• Purchase — [{shop}]({buy}){dollars}\n"
               f"• Market — [{site}]({market})")
        lines.append((order,entry))
    return [entry for _,entry in sorted(lines,key=lambda pair:pair[0])]

async def post_agenda(ch,day,entries):
    embeds=ch.permissions_for(ch.guild.me).embed_links
    title=f"{day:%A, %B} {day.day} • US drops • Pacific time"
    groups=[]
    for item in entries:
        if not groups or len(groups[-1])+len(item)+2 > (3900 if embeds else 1870):
            groups.append(item)
        else:
            groups[-1]+="\n\n"+item
    for i,body in enumerate(groups,1):
        key=f"{day.isoformat()}-format2-{i}"
        if db.execute("SELECT 1 FROM calendar_posts WHERE day=?",(key,)).fetchone():
            continue
        heading=title+(f"  ({i}/{len(groups)})" if len(groups)>1 else "")
        kwargs={"allowed_mentions":discord.AllowedMentions.none()}
        if embeds:
            kwargs["embed"]=discord.Embed(title=heading,description=body,colour=0x23C6AD)
        else:
            kwargs.update(content=f"## {heading}\n{body}",suppress_embeds=True)
        posted=await ch.send(silent=True,**kwargs)
        db.execute("INSERT OR IGNORE INTO calendar_posts VALUES (?)",(key,))
        print("Agenda delivered",day,posted.jump_url,flush=True)

@tasks.loop(minutes=30)
async def calendars():
    await bot.wait_until_ready()
    try:
        now=datetime.datetime.now(PACIFIC)
        if now.date().isoformat()=="2026-12-17" and now.hour<2:
            channel=bot.get_guild(server.id).get_channel_or_thread(int(os.environ["DEAL_CHANNEL_ID"]))
            await post_agenda(channel,now.date(),["**Nike Ovolo \u00b7 IQ7317-001**\n\u2022 Release time \u2014 7:00 AM PST\n\u2022 Purchase \u2014 [Nike SNKRS](https://www.nike.com/launch/t/ovolo-metallic-silver-and-black) \u00b7 $190\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=IQ7317-001)", "**Air Trainer SC Low x Homerun \u00b7 IV5571-001**\n\u2022 Release time \u2014 7:00 AM PST\n\u2022 Purchase \u2014 [Nike SNKRS](https://www.nike.com/launch/t/air-trainer-sc-low-homerun-black-and-white) \u00b7 $120\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=IV5571-001)", "**Tatum 5 \u00b7 IO1746-600**\n\u2022 Release time \u2014 7:00 AM PST\n\u2022 Purchase \u2014 [Nike search](https://www.nike.com/w?q=IO1746-600) \u00b7 $135\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=IO1746-600)", "**Nike 24.7 \u00b7 IR0450-001**\n\u2022 Release time \u2014 7:00 AM PST\n\u2022 Purchase \u2014 [Nike search](https://www.nike.com/w?q=IR0450-001) \u00b7 $160\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=IR0450-001)", "**Nike 24.7 \u00b7 IR0451-001**\n\u2022 Release time \u2014 7:00 AM PST\n\u2022 Purchase \u2014 [Nike search](https://www.nike.com/w?q=IR0451-001) \u00b7 $160\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=IR0451-001)", "**Nike Ovolo \u00b7 IQ7315-001**\n\u2022 Release time \u2014 7:00 AM PST\n\u2022 Purchase \u2014 [Nike search](https://www.nike.com/w?q=IQ7315-001) \u00b7 $190\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=IQ7315-001)", "**Joe Freshgoods x New Balance 990v3 \"Chocolate Milk\" \u00b7 U9909XE**\n\u2022 Release time \u2014 TBD\n\u2022 Purchase \u2014 [New Balance search](https://www.newbalance.com/search/?q=U9909XE) \u00b7 $220\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=U9909XE)", "**Joe Freshgoods x New Balance 990v3 \"Half A Day\" \u00b7 U9904WG**\n\u2022 Release time \u2014 TBD\n\u2022 Purchase \u2014 [New Balance search](https://www.newbalance.com/search/?q=U9904WG) \u00b7 $220\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=U9904WG)", "**Joe Freshgoods x New Balance 990v3 \"Super Donut\" \u00b7 U99013E**\n\u2022 Release time \u2014 TBD\n\u2022 Purchase \u2014 [New Balance search](https://www.newbalance.com/search/?q=U99013E) \u00b7 $220\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=U99013E)", "**New Balance 991 Luxe \u00b7 M991LK1**\n\u2022 Release time \u2014 TBD\n\u2022 Purchase \u2014 [New Balance search](https://www.newbalance.com/search/?q=M991LK1) \u00b7 $270\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=M991LK1)", "**New Balance 992 \u00b7 U992GP**\n\u2022 Release time \u2014 TBD\n\u2022 Purchase \u2014 [New Balance search](https://www.newbalance.com/search/?q=U992GP) \u00b7 $200\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=U992GP)", "**Lil Uzi Vert & Vans Take the Authentic to the Cosmos \u00b7 VN0010WY3TD**\n\u2022 Release time \u2014 TBD\n\u2022 Purchase \u2014 [Vans search](https://www.vans.com/en-us/search?q=VN0010WY3TD) \u00b7 $100\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=VN0010WY3TD)", "**Lil Uzi Vert x Vans Old Skool 36 \u201cWhite LUV/Pink Cosmos\u201d \u00b7 VN0010X23TG**\n\u2022 Release time \u2014 TBD\n\u2022 Purchase \u2014 [Vans search](https://www.vans.com/en-us/search?q=VN0010X23TG) \u00b7 $110\n\u2022 Market \u2014 [StockX search](https://stockx.com/search?s=VN0010X23TG)"])
        if (now.hour==18 and getattr(bot,"evening_refresh",None)!=now.date()) or not getattr(bot,"calendar_checked",0) or time.time()-bot.calendar_checked>=10800:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=22)) as session:
                await asyncio.gather(*(refresh_calendar(session,src) for src in CALENDARS if not src.startswith(("Sneaker News","SN Jordan"))))
            bot.calendar_checked=time.time()
            if now.hour==18:
                bot.evening_refresh=now.date()
        day=now.date()+datetime.timedelta(days=1)
        body=calendar_digest(day)
        print("Calendar tomorrow",len(body),flush=True)
        if now.hour>=18 and body and not db.execute("SELECT 1 FROM calendar_posts WHERE day=?",(day.isoformat(),)).fetchone():
            ch=bot.get_guild(server.id).get_channel_or_thread(int(os.environ["DEAL_CHANNEL_ID"]))
            posted=await post_agenda(ch,day,body)
            print("Agenda",day,posted.jump_url,flush=True)
            db.execute("INSERT OR IGNORE INTO calendar_posts VALUES (?)",(day.isoformat(),))
    except Exception as exc:
        print("Calendar error",type(exc).__name__,flush=True)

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
