import discord
from discord.ext import commands
from discord import app_commands
import random
import asyncio
import os
from typing import Dict, List, Optional

# ====================== إعدادات اللعبة ======================
ROLE_IMAGES = {
    "الذيب": "https://i.imgur.com/2z3kL9p.png",      # غير هذه الروابط بصور حقيقية
    "القروي": "https://i.imgur.com/5vXjK2m.png",
    "المحقق": "https://i.imgur.com/detective.png",
    "الحارس": "https://i.imgur.com/guard.png",
    "الملك": "https://i.imgur.com/king.png",
    "العمدة": "https://i.imgur.com/mayor.png",
    "الطبيب": "https://i.imgur.com/doctor.png",
    "المغرية": "https://i.imgur.com/seductress.png",
    "أم زكي": "https://i.imgur.com/omzaki.png",
}

WIN_WOLVES = [
    "🐺 **الذيابة فازوا!** سيطروا على القرية بالكامل 🥩",
    "🌕 القرية أصبحت مملكة الذئاب!"
]
WIN_VILLAGERS = [
    "🧑‍🌾 **انتصار ساحق للقرويين!** القرية آمنة الآن 🎉",
    "👵 أم زكي ترقص فرحاً.. الذيابة انقرضوا!"
]

# حفظ الألعاب الجارية
active_games: Dict[int, "GameSession"] = {}

# ====================== كلاس اللعبة الرئيسي ======================
class GameSession:
    def __init__(self, channel: discord.TextChannel, host: discord.Member, players: List[discord.Member]):
        self.channel = channel
        self.host = host
        self.alive: Dict[int, discord.Member] = {p.id: p for p in players}
        self.roles: Dict[int, str] = {}
        self.wolves: List[int] = []
        self.night_count = 0
        self.protected = None      # الحارس
        self.saved = None          # الطبيب
        self.king_used = False
        self.mayor_id = None
        self.votes: Dict[int, int] = {}
        self.is_night = True
        self.game_running = True
        self.wolves_channel: Optional[discord.TextChannel] = None

    def assign_roles(self):
        n = len(self.alive)
        num_wolves = max(1, n // 4)
        pool = ["الذيب"] * num_wolves
        specials = ["المحقق", "الحارس", "الطبيب", "أم زكي", "العمدة", "المغرية", "الملك"]
        random.shuffle(specials)

        for i in range(n - num_wolves):
            role = specials[i] if i < len(specials) and n >= 7 else "القروي"
            pool.append(role)

        random.shuffle(pool)
        players_list = list(self.alive.values())
        for i, player in enumerate(players_list):
            role = pool[i]
            self.roles[player.id] = role
            if role == "الذيب":
                self.wolves.append(player.id)
            if role == "العمدة":
                self.mayor_id = player.id

    async def send_roles(self):
        for player in list(self.alive.values()):
            role = self.roles[player.id]
            embed = discord.Embed(
                title=f"🎭 دورك: {role}",
                description="لا تخبر أحدًا! العب بذكاء.",
                color=0x8B0000 if role == "الذيب" else 0x00b0ff
            )
            if ROLE_IMAGES.get(role):
                embed.set_image(url=ROLE_IMAGES[role])
            try:
                await player.send(embed=embed)
            except:
                await self.channel.send(f"{player.mention} لم أستطع إرسال دوره، فعّل الخاص.")

    async def create_wolves_channel(self):
        if self.wolves_channel:
            return
        overwrites = {
            self.channel.guild.default_role: discord.PermissionOverwrite(read_messages=False),
        }
        for wolf_id in self.wolves:
            member = self.channel.guild.get_member(wolf_id)
            if member:
                overwrites[member] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

        self.wolves_channel = await self.channel.guild.create_text_channel(
            name=f"🌙-غرفة-الذياب-{self.night_count}",
            overwrites=overwrites
        )
        await self.wolves_channel.send("**🐺 مرحباً بالذياب**\nهذه غرفتكم السرية. تنسيقوا هنا.")

# ====================== Views ======================
class DayVoteView(discord.ui.View):
    def __init__(self, game: GameSession):
        super().__init__(timeout=80)
        self.game = game

        options = [discord.SelectOption(label=p.display_name[:25], value=str(p.id)) 
                  for p in game.alive.values()]
        self.select = discord.ui.Select(placeholder="اختر من تريد إعدامه", options=options)
        self.select.callback = self.on_vote
        self.add_item(self.select)

    async def on_vote(self, interaction: discord.Interaction):
        target_id = int(self.select.values[0])
        self.game.votes[interaction.user.id] = target_id
        await interaction.response.send_message(
            f"✅ تم تسجيل صوتك على **{self.game.alive[target_id].display_name}**", 
            ephemeral=True
        )

class NightActionView(discord.ui.View):
    def __init__(self, game: GameSession, role: str, title: str):
        super().__init__(timeout=60)
        self.game = game
        self.role = role

        options = [discord.SelectOption(label=p.display_name[:25], value=str(p.id)) 
                  for p in game.alive.values()]
        self.select = discord.ui.Select(placeholder=title, options=options)
        self.select.callback = self.on_action
        self.add_item(self.select)

    async def on_action(self, interaction: discord.Interaction):
        target_id = int(self.select.values[0])
        player_id = interaction.user.id

        if self.role == "المحقق":
            role = self.game.roles.get(target_id, "غير معروف")
            await interaction.user.send(f"🔍 **{self.game.alive[target_id].display_name}** هو: **{role}**")
        elif self.role == "الحارس":
            self.game.protected = target_id
            await interaction.user.send(f"🛡️ حميت **{self.game.alive[target_id].display_name}**")
        elif self.role == "الطبيب":
            self.game.saved = target_id
            await interaction.user.send(f"⚕️ ستنقذ **{self.game.alive[target_id].display_name}**")
        elif self.role == "الملك" and not self.game.king_used:
            self.game.king_used = True
            self.game.alive.pop(target_id, None)
            await self.game.channel.send(f"👑 **الملك** أعدم {self.game.alive.get(target_id, interaction.user).mention}!")
        elif self.role == "المغرية":
            await interaction.user.send(f"💃 زرت **{self.game.alive[target_id].display_name}**")

        await interaction.response.send_message("✅ تم تنفيذ الفعل", ephemeral=True)

# ====================== اللوبي ======================
class GameLobby(discord.ui.View):
    def __init__(self, host: discord.Member):
        super().__init__(timeout=None)
        self.host = host
        self.players: List[discord.Member] = [host]

    def generate_embed(self):
        embed = discord.Embed(
            title="🐺 لعبة الذيب",
            description=f"👑 **راعي اللعبة:** {self.host.mention}\n👥 **اللاعبين:** {len(self.players)}/{30}",
            color=discord.Color.dark_red()
        )
        embed.add_field(
            name="اللاعبين المنضمين:",
            value="\n".join(f"• {p.display_name}" for p in self.players) or "لا أحد بعد",
            inline=False
        )
        return embed

    @discord.ui.button(label="أنا معكم 🏃‍♂️", style=discord.ButtonStyle.success)
    async def join(self, interaction: discord.Interaction, button):
        if interaction.user in self.players:
            return await interaction.response.send_message("أنت داخل بالفعل!", ephemeral=True)
        if len(self.players) >= 30:
            return await interaction.response.send_message("اللعبة ممتلئة!", ephemeral=True)
        self.players.append(interaction.user)
        await interaction.response.edit_message(embed=self.generate_embed(), view=self)

    @discord.ui.button(label="بهج 🚪", style=discord.ButtonStyle.danger)
    async def leave(self, interaction: discord.Interaction, button):
        if interaction.user == self.host:
            return await interaction.response.send_message("الهوست لا يستطيع الخروج!", ephemeral=True)
        if interaction.user in self.players:
            self.players.remove(interaction.user)
            await interaction.response.edit_message(embed=self.generate_embed(), view=self)

    @discord.ui.button(label="🔥 ابدأ اللعبة", style=discord.ButtonStyle.primary)
    async def start(self, interaction: discord.Interaction, button):
        if interaction.user != self.host:
            return await interaction.response.send_message("فقط الهوست يستطيع البدء!", ephemeral=True)
        if len(self.players) < 5:
            return await interaction.response.send_message("يحتاج اللعبة 5 لاعبين على الأقل!", ephemeral=True)

        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(view=self)

        game = GameSession(interaction.channel, self.host, self.players[:])
        game.assign_roles()
        await game.send_roles()
        await game.create_wolves_channel()

        active_games[interaction.channel_id] = game

        await interaction.followup.send("✅ **تم توزيع الأدوار بنجاح!** الليل الأول بدأ 🌙")
        await night_phase(game)

# ====================== مراحل اللعب ======================
async def night_phase(game: GameSession):
    if not game.game_running: return
    game.night_count += 1
    game.votes.clear()
    game.protected = None
    game.saved = None
    game.is_night = True

    await game.channel.send(f"🌙 **الليل رقم {game.night_count}** بدأ.. ناموا!")

    for pid, member in list(game.alive.items()):
        role = game.roles.get(pid)
        try:
            if role == "الذيب":
                await member.send("🐺 اختر الضحية لهذه الليلة:", view=NightActionView(game, "الذيب", "اختر الضحية"))
            elif role in ["المحقق", "الحارس", "الطبيب", "المغرية"]:
                await member.send(f"🎭 **{role}**:", view=NightActionView(game, role, f"اختر هدفك كـ{role}"))
            elif role == "الملك" and not game.king_used:
                await member.send("👑 **الملك**:", view=NightActionView(game, "الملك", "اختر من ستعدمه"))
        except:
            pass

    await asyncio.sleep(55)
    await resolve_night(game)

async def resolve_night(game: GameSession):
    if not game.game_running: return

    # تنفيذ قتل الذياب
    if game.wolves and game.votes:
        kill_target = max(set(game.votes.values()), key=list(game.votes.values()).count)
        if kill_target in game.alive:
            if kill_target == game.protected or kill_target == game.saved:
                await game.channel.send(f"🛡️ **{game.alive[kill_target].mention}** تم إنقاذه!")
            else:
                victim = game.alive.pop(kill_target, None)
                await game.channel.send(f"💀 **{victim.mention}** قُتل في الليل!")

                # أم زكي
                if game.roles.get(kill_target) == "أم زكي":
                    alive_wolves = [game.alive[p] for p in game.wolves if p in game.alive]
                    if alive_wolves:
                        revealed = random.choice(alive_wolves)
                        await game.channel.send(f"👵 **أم زكي** فضحت: **{revealed.mention}** هو ذيب!")

    if await check_win(game):
        return
    await day_phase(game)

async def day_phase(game: GameSession):
    if not game.game_running: return
    game.votes.clear()
    game.is_night = False

    await game.channel.send(f"☀️ **النهار رقم {game.night_count}** — حان وقت النقاش!")

    view = DayVoteView(game)
    await game.channel.send("⚖️ **صوتوا على من تريدون إعدامه:**", view=view)

    await asyncio.sleep(70)
    await resolve_day(game)

async def resolve_day(game: GameSession):
    if not game.game_running: return
    if not game.votes:
        await game.channel.send("😐 لم يصوت أحد هذه الجولة.")
    else:
        vote_count = {}
        for voter, target in game.votes.items():
            count = 2 if voter == game.mayor_id else 1
            vote_count[target] = vote_count.get(target, 0) + count

        if vote_count:
            target_id = max(vote_count, key=vote_count.get)
            victim = game.alive.pop(target_id, None)
            if victim:
                await game.channel.send(f"⚖️ **تم إعدام** {victim.mention} بالأغلبية!")

    if await check_win(game):
        return
    await night_phase(game)

async def check_win(game: GameSession):
    wolves_alive = sum(1 for pid in game.alive if game.roles.get(pid) == "الذيب")
    total_alive = len(game.alive)

    if wolves_alive == 0:
        await game.channel.send(random.choice(WIN_VILLAGERS))
        await end_game(game)
        return True
    if wolves_alive >= total_alive - wolves_alive:
        await game.channel.send(random.choice(WIN_WOLVES))
        await end_game(game)
        return True
    return False

async def end_game(game: GameSession):
    game.game_running = False
    if game.wolves_channel:
        try:
            await game.wolves_channel.delete()
        except:
            pass
    active_games.pop(game.channel.id, None)

# ====================== أوامر إدارية ======================
@bot.tree.command(name="stop", description="إيقاف اللعبة الحالية")
@app_commands.checks.has_permissions(manage_channels=True)
async def stop_game(interaction: discord.Interaction):
    if interaction.channel_id in active_games:
        game = active_games[interaction.channel_id]
        await end_game(game)
        await interaction.response.send_message("🛑 تم إيقاف اللعبة بنجاح.")
    else:
        await interaction.response.send_message("❌ لا توجد لعبة جارية.", ephemeral=True)

@bot.tree.command(name="status", description="عرض حالة اللعبة")
async def game_status(interaction: discord.Interaction):
    game = active_games.get(interaction.channel_id)
    if not game:
        return await interaction.response.send_message("❌ لا توجد لعبة جارية.", ephemeral=True)

    embed = discord.Embed(title="📊 حالة لعبة الذيب", color=discord.Color.gold())
    embed.add_field(name="المرحلة", value="🌙 الليل" if game.is_night else "☀️ النهار", inline=True)
    embed.add_field(name="الأحياء", value=len(game.alive), inline=True)
    embed.add_field(name="الذياب", value=len(game.wolves), inline=True)
    embed.add_field(name="الدور", value=game.night_count, inline=True)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="reset", description="إعادة تعيين اللعبة")
@app_commands.checks.has_permissions(administrator=True)
async def reset_game(interaction: discord.Interaction):
    if interaction.channel_id in active_games:
        await end_game(active_games[interaction.channel_id])
    await interaction.response.send_message("🔄 تم إعادة تعيين اللعبة.")

# ====================== تشغيل البوت ======================
class WolfBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=discord.Intents.all())

    async def setup_hook(self):
        await self.tree.sync()
        print("🚀 بوت لعبة الذيب - النسخة الكاملة شغال!")

bot = WolfBot()

@bot.tree.command(name="الذيب", description="ابدأ لعبة الذيب")
async def start_game(interaction: discord.Interaction):
    view = GameLobby(host=interaction.user)
    await interaction.response.send_message(embed=view.generate_embed(), view=view)

# ====================== RUN ======================
if __name__ == "__main__":
    TOKEN = os.getenv("DISCORD_TOKEN")
    if TOKEN:
        bot.run(TOKEN)
    else:
        print("❌ يرجى إضافة DISCORD_TOKEN في Environment Variables على Render")