import discord
from discord.ext import commands
from discord import app_commands
import random
import asyncio
from collections import Counter

# ==========================================
# 1. إعدادات الصور والنكت والروابط
# ==========================================

# نصيحة: استبدل الروابط هذه بروابط صور حقيقية من سيرفرك
ROLE_IMAGES = {
    "الذيب": "https://i.imgur.com/example_wolf.png",       
    "القروي": "https://i.imgur.com/example_villager.png",      
    "المحقق": "https://i.imgur.com/example_investigator.png",      
    "الحارس": "https://i.imgur.com/example_guard.png",      
    "الملك": "https://i.imgur.com/example_king.png",        
    "العمدة": "https://i.imgur.com/example_mayor.png",      
    "الطبيب": "https://i.imgur.com/example_doctor.png",      
    "المغرية": "https://i.imgur.com/example_temptress.png",    
    "أم زكي": "https://i.imgur.com/example_omzaki.png",      
}

WIN_WOLVES = [
    "🐺 الذيابة تعشوا عليكم! بالعافية عليهم، القرويين صاروا شاورما! 🥩",
    "😂 القرويين جابوا العيد.. والذيابة يحتفلون ببطون مليانة ولعبوا فيهم لعب!"
]

WIN_VILLAGERS = [
    "🧑‍🌾 كفووو! القرية نظفت من الذيابة، روحوا ناموا بأمان يا شيوخ.",
    "🎉 الذيابة اندعسوا! القرويين أثبتوا إن الذكاء والتحجير يغلب الأنياب."
]

JOKES_DEATH = [
    "راح فيها المسكين، جابوا أجله وهو ما يندرى عن الدنيا 😂",
    "ودع الملاعب مبكر، عطوه باند من الحياة وبدون تفاهم 💀",
    "أكلوه الذيابة ما خلوا منه إلا عظام ونعاله الله يكرمكم 👞"
]

# ==========================================
# 2. محرك اللعبة الأساسي
# ==========================================

class GameSession:
    def __init__(self, channel):
        self.channel = channel
        self.players = {}  # {Member: Role}
        self.alive_players = []
        self.night_actions = {} # {Player: Target}
        self.votes = {} # {Player: {"target": ID, "weight": X}}
        
        # سجل المهارات المستهلكة (المرة الواحدة)
        self.used_skills = {
            "المحقق": set(),
            "الحارس": set(),
            "الملك": set()
        }
        self.last_doctor_target = {} # عشان الدكتور ما يحمي نفس الشخص مرتين ورا بعض

    def check_win(self):
        wolves = [p for p in self.alive_players if self.players[p] == "الذيب"]
        villagers = [p for p in self.alive_players if self.players[p] != "الذيب"]
        
        if len(wolves) == 0:
            return "villagers"
        elif len(wolves) >= len(villagers):
            return "wolves"
        return None

# ==========================================
# 3. واجهات وقوائم الاختيار
# ==========================================

# قائمة اختيار الأهداف في الليل
class NightActionSelect(discord.ui.Select):
    def __init__(self, game: GameSession, player: discord.Member, role: str):
        self.game = game
        self.player = player
        self.role = role
        
        options = []
        for p in game.alive_players:
            if role == "الذيب" and game.players[p] == "الذيب":
                continue # الذيب ما يقتل خويه الذيب
            options.append(discord.SelectOption(label=p.display_name, value=str(p.id)))
            
        super().__init__(placeholder="اختر الشخص المستهدف...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        target_id = int(self.values[0])
        target = discord.utils.get(self.game.alive_players, id=target_id)
        
        if not target:
            await interaction.response.send_message("اللاعب هذا مهوب موجود أو مات!", ephemeral=True)
            return

        # تطبيق شروط المهارات الخاصة
        if self.role == "الطبيب" and self.game.last_doctor_target.get(self.player) == target:
            await interaction.response.send_message("❌ ما تقدر تحمي نفس الشخص ليلتين ورا بعض! اختر غيره.", ephemeral=True)
            return

        self.game.night_actions[self.player] = target
        
        # ردود فعل فورية لبعض الأدوار (مثل المحقق)
        if self.role == "المحقق":
            self.game.used_skills["المحقق"].add(self.player)
            target_role = self.game.players[target]
            await interaction.response.send_message(f"🔍 **تقرير المحقق السري:** اللاعب {target.mention} دوره هو: **{target_role}**!", ephemeral=True)
            return
            
        if self.role == "الحارس":
            self.game.used_skills["الحارس"].add(self.player)

        if self.role == "الطبيب":
            self.game.last_doctor_target[self.player] = target

        await interaction.response.send_message(f"🤫 تم تسجيل اختيارك السري بنجاح على: {target.display_name}", ephemeral=True)

class NightPhaseView(discord.ui.View):
    def __init__(self, game: GameSession):
        super().__init__(timeout=45)
        self.game = game

    @discord.ui.button(label="🌙 استخدم قدرتك الليلية", style=discord.ButtonStyle.primary, custom_id="night_skill_btn")
    async def action_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user not in self.game.alive_players:
            await interaction.response.send_message("أنت ميت يا قلبي، تفرج وانت ساكت 👻", ephemeral=True)
            return
            
        role = self.game.players[interaction.user]
        if role in ["القروي", "أم زكي", "الملك", "العمدة"]:
            await interaction.response.send_message("💤 أنت ما عندك قدرة تسويها بالليل، ارقد بس وخلك جاهز للصبح!", ephemeral=True)
            return

        # التحقق من المهارات ذات الاستخدام الواحد
        if role in self.game.used_skills and interaction.user in self.game.used_skills[role]:
            await interaction.response.send_message("❌ أنت استخدمت قدرتك هذي مرة وحدة بالجيم وخلاص بح! ما تقدر تعيدها.", ephemeral=True)
            return
            
        view = discord.ui.View()
        view.add_item(NightActionSelect(self.game, interaction.user, role))
        await interaction.response.send_message("🤫 اختر هدفك من القائمة بالخفاء وبدون ما أحد يدري:", view=view, ephemeral=True)

# قائمة التصويت بالنهار
class DayVoteSelect(discord.ui.Select):
    def __init__(self, game: GameSession, player: discord.Member):
        self.game = game
        self.player = player
        options = [discord.SelectOption(label="💤 تخطي التصويت (سكيب)", value="skip")]
        for p in game.alive_players:
            if p != player: # ما يصوت على نفسه
                options.append(discord.SelectOption(label=p.display_name, value=str(p.id)))
            
        super().__init__(placeholder="من الشايب أو الذيب بينهم؟ صوّت هنا...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        target_val = self.values[0]
        role = self.game.players[self.player]
        
        # حساب وزن الصوت (العمدة صوته بـ 2)
        vote_weight = 2 if role == "العمدة" else 1
        
        self.game.votes[self.player] = {"target": target_val, "weight": vote_weight}
        await interaction.response.send_message("🗳️ تم تسجيل صوتك بالسر والعلن عند المحكمة!", ephemeral=True)

class DayPhaseView(discord.ui.View):
    def __init__(self, game: GameSession):
        super().__init__(timeout=60)
        self.game = game

    @discord.ui.button(label="🗳️ اضغط هنا للتصويت", style=discord.ButtonStyle.danger, custom_id="day_vote_btn")
    async def vote_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user not in self.game.alive_players:
            await interaction.response.send_message("الميتين مالهم صوت في شؤون القرية! 👻", ephemeral=True)
            return
            
        view = discord.ui.View()
        view.add_item(DayVoteSelect(self.game, interaction.user))
        await interaction.response.send_message("اختر الضحية المشتبه فيه:", view=view, ephemeral=True)

    @discord.ui.button(label="👑 قدرة الملك (طرد فوري)", style=discord.ButtonStyle.secondary, custom_id="king_skill_btn")
    async def king_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user not in self.game.alive_players:
            await interaction.response.send_message("أنت ميت!", ephemeral=True)
            return
            
        if self.game.players[interaction.user] != "الملك":
            await interaction.response.send_message("❌ هذي صلاحيات ملوك وأنت قروي كحيان ما تقدر!", ephemeral=True)
            return
            
        if interaction.user in self.game.used_skills["الملك"]:
            await interaction.response.send_message("❌ استخدمت هيبة الملك وطردت واحد من قبل، ما تقدر تعيدها!", ephemeral=True)
            return

        # فتح قائمة للملك ليختار طرد فوري
        options = []
        for p in self.game.alive_players:
            if p != interaction.user:
                options.append(discord.SelectOption(label=p.display_name, value=str(p.id)))
                
        if not options:
            await interaction.response.send_message("مافيه أحد تطرده!", ephemeral=True)
            return

        king_view = discord.ui.View()
        king_select = discord.ui.Select(placeholder="اختر من تبي تبيده فوراً...", options=options)
        
        async def king_callback(inter: discord.Interaction):
            t_id = int(king_select.values[0])
            target = discord.utils.get(self.game.alive_players, id=t_id)
            if target:
                self.game.alive_players.remove(target)
                self.game.used_skills["الملك"].add(interaction.user)
                await inter.response.send_message(f"👑 تم استخدام أمر ملكي مطاع!", ephemeral=True)
                await self.game.channel.send(f"🚨 **أمر ملكي صاعق!** الملك {interaction.user.mention} قرر طرد {target.mention} فوراً وبدون تصويت! (دوره كان: {self.game.players[target]})")
        
        king_select.callback = king_callback
        king_view.add_item(king_select)
        await interaction.response.send_message("اختر الضحية جلالتك:", view=king_view, ephemeral=True)

# ==========================================
# 4. اللوبي (غرفة الانتظار) وشرح اللعبة
# ==========================================

class GameLobby(discord.ui.View):
    def __init__(self, host: discord.Member):
        super().__init__(timeout=None)
        self.host = host
        self.players = [host]
        self.max_players = 30
        self.min_players = 4

    def generate_embed(self):
        embed = discord.Embed(
            title="🐺 لعبة الذيب - Vale Community",
            description="الذيابة بيننا.. جهزوا أعذاركم، وذكائكم، وتحجيركم لبعض!\n\n"
                        f"👑 **راعي القيم (الهوست):** {self.host.mention}\n"
                        f"👥 **عدد المنضمين الآن:** `{len(self.players)}/{self.max_players}`",
            color=discord.Color.red()
        )
        players_list = "\n".join([f"• {p.mention} ({p.display_name})" for p in self.players])
        embed.add_field(name="قائمة المقاتلين الحالية:", value=players_list or "محد دخل للحين 😢", inline=False)
        embed.set_footer(text="أقل عدد للبدء هو 4 لاعبين.. اخلصوا علينا وادخلوا!")
        return embed

    @discord.ui.button(label="أنا معكم 🏃‍♂️", style=discord.ButtonStyle.success, custom_id="join_game")
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user in self.players:
            await interaction.response.send_message("يا سبيكة أنت داخل باللعبة أصلاً! 😂", ephemeral=True)
            return
        if len(self.players) >= self.max_players:
            await interaction.response.send_message("القرية قفلت وما فيها ولا مكان، انتظر القيم الجاي.", ephemeral=True)
            return
        
        self.players.append(interaction.user)
        await interaction.response.edit_message(embed=self.generate_embed(), view=self)

    @discord.ui.button(label="بهج (خروج) 🚪", style=discord.ButtonStyle.danger, custom_id="leave_game")
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user == self.host:
            await interaction.response.send_message("أنت راعي القيم! ما تقدر تطلع وتخليهم، احذف الرسالة إذا بتكنسل.", ephemeral=True)
            return
        if interaction.user not in self.players:
            await interaction.response.send_message("تستهبل؟ أنت مو معهم عشان تطلع أصلاً! 👻", ephemeral=True)
            return
        
        self.players.remove(interaction.user)
        await interaction.response.edit_message(embed=self.generate_embed(), view=self)

    @discord.ui.button(label="شرح اللعبة وش المهارات؟ 📜", style=discord.ButtonStyle.secondary, custom_id="how_to_play")
    async def rules_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        rules_embed = discord.Embed(title="📜 مهارات وأدوار لعبة الذيب بالكامل:", color=discord.Color.blue())
        rules_embed.add_field(name="🐺 الذيب", value="يحاول ياكل القرويين بالليل بدون ما ينكشف ويتحكم بالقرية.", inline=False)
        rules_embed.add_field(name="🧑‍🌾 القروي", value="شخص غلبان ماله مهارة، بس يشغل ذكاءه بالنهار بالتصويت والتحجير.", inline=False)
        rules_embed.add_field(name="🔍 المحقق", value="يكشف هوية (دور) أي لاعب **مرة واحدة فقط** طوال القيم بالليل.", inline=False)
        rules_embed.add_field(name="🛡️ الحارس", value="يعطي درع حماية لأي لاعب يحميه من الغدر **مرة واحدة فقط** بالجيم.", inline=False)
        rules_embed.add_field(name="👑 الملك", value="عنده هيبة؛ يقدر يطرد أي لاعب فوراً وبدون تصويت **مرة واحدة فقط** بالنهار.", inline=False)
        rules_embed.add_field(name="🏛️ العمدة", value="وجيه القرية، صوته بالنهار وقت الإعدام ينحسب عن **صوتين**!", inline=False)
        rules_embed.add_field(name="⚕️ الطبيب", value="يختار شخص كل ليلة يحميه من هجوم الذيابة (بس ما يختار نفس الشخص مرتين ورا بعض).", inline=False)
        rules_embed.add_field(name="💃 المغرية", value="لو زارت ذيب تموت معه من الصدمة! ولو هجمت الذيابة على شخص عادي وهي عنده تحميه.", inline=False)
        rules_embed.add_field(name="👵 أم زكي", value="حق السوالف؛ لو قتلوها الذيابة بالليل، تفضح وتصرخ باسم واحد منهم فوراً بالعام قبل تموت!", inline=False)
        
        await interaction.response.send_message(embed=rules_embed, ephemeral=True)

    @discord.ui.button(label="🔥 ابدأ المذبحة", style=discord.ButtonStyle.primary, custom_id="start_game")
    async def start_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user != self.host:
            await interaction.response.send_message("العب غيرها! بس الهوست يقدر يبدأ اللعبة 😜", ephemeral=True)
            return
        if len(self.players) < self.min_players:
            await interaction.response.send_message(f"⚠️ هجولة هي؟ لازم على الأقل {self.min_players} لاعبين عشان المتعة!", ephemeral=True)
            return

        # إغلاق الأزرار وبدء توزيع الأدوار
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(embed=self.generate_embed(), view=self)
        
        await interaction.followup.send("🎲 **قاعدين نوزع الأدوار السحرية الحين... كل واحد يجهز حاله ويشيك الرسالة المخفية الحين بالأسفل!**")
        
        game = GameSession(interaction.channel)
        await distribute_roles(interaction, self.players, game)

# ==========================================
# 5. نظام توزيع الأدوار الموزون تلقائياً
# ==========================================

async def distribute_roles(interaction, players, game):
    num_players = len(players)
    num_wolves = max(1, num_players // 4) # ربع اللاعبين ذيابة تلقائياً
    
    pool = ["الذيب"] * num_wolves
    special_roles = ["الطبيب", "المحقق", "الحارس", "أم زكي", "العمدة", "المغرية", "الملك"]
    random.shuffle(special_roles)
    
    remaining = num_players - num_wolves
    for i in range(remaining):
        if i < len(special_roles) and num_players >= 5:
            pool.append(special_roles[i])
        else:
            pool.append("القروي")
            
    random.shuffle(pool)
    
    for i, player in enumerate(players):
        role = pool[i]
        game.players[player] = role
        game.alive_players.append(player)
        
        # إرسال الدور عبر رسالة مخفية بالعام (أضمن وأسرع من الخاص المقفل)
        embed = discord.Embed(title=f"🎭 دورك السري هو: {role}", description="اسكت ولا تطلع صوت ولا تفتح فمك لأي أحد بالسيرفر! العبها صح وعش الدور.", color=discord.Color.purple())
        if ROLE_IMAGES.get(role):
            embed.set_thumbnail(url=ROLE_IMAGES[role])
        
        try:
            await interaction.followup.send(content=f"🔔 {player.mention} اضغط هنا عشان تشوف دورك!", embed=embed, ephemeral=True)
        except:
            pass

    await asyncio.sleep(5)
    await run_game_loop(game)

# ==========================================
# 6. دورة اللعبة الحقيقية (Game Loop)
# ==========================================

async def run_game_loop(game: GameSession):
    day_number = 1
    
    while True:
        # ----------------------------------
        # مرحلة الليل (Night Phase)
        # ----------------------------------
        game.night_actions.clear()
        
        night_embed = discord.Embed(
            title=f"🌙 حلّ الليل في القرية - اليوم {day_number}", 
            description="القرية نايمة الحين بالكامل.. أصحاب القدرات الليلية (الذيب، الطبيب، الحارس، المحقق، المغرية) اضغطوا الزر تحت وسووا فعالياتكم بالخفاء!\n\n⏳ **الوقت المتاح:** 45 ثانية فقط وعقارب الساعة تمشي!", 
            color=discord.Color.dark_blue()
        )
        night_view = NightPhaseView(game)
        night_msg = await game.channel.send(embed=night_embed, view=night_view)
        
        await asyncio.sleep(45) # انتظار 45 ثانية للأكشن
        
        # قفل الأزرار بعد انتهاء الوقت
        for child in night_view.children:
            child.disabled = True
        await night_msg.edit(view=night_view)

        # تحكيم وتطبيق منطق الليل بالكامل
        wolf_targets = []
        doctor_target = None
        guard_target = None
        temptress_target = None

        for p, target in game.night_actions.items():
            role = game.players[p]
            if role == "الذيب":
                wolf_targets.append(target)
            elif role == "الطبيب":
                doctor_target = target
            elif role == "الحارس":
                guard_target = target
            elif role == "المغرية":
                temptress_target = target

        dead_this_night = []

        # 1. حساب هجوم الذيابة
        most_voted_by_wolves = Counter(wolf_targets).most_common(1)
        if most_voted_by_wolves:
            victim = most_voted_by_wolves[0][0]
            
            # حمايات الطبيب والحارس والمغرية
            is_protected = False
            if victim == doctor_target or victim == guard_target:
                is_protected = True
            if temptress_target == victim and game.players[victim] != "الذيب":
                is_protected = True # المغرية تحمي الشخص العادي من الموت

            if not is_protected:
                dead_this_night.append(victim)
                
                # مهارة أم زكي الموت الفاجع والـ Revenge
                if game.players[victim] == "أم زكي":
                    wolves = [p for p in game.alive_players if game.players[p] == "الذيب"]
                    if wolves:
                        exposed = random.choice(wolves)
                        await game.channel.send(f"👵 **أم زكي قبل ما تطلع روحها صرخت وقالت:** 'يا عيال الحقوااا {exposed.mention} تراااااه ذيييييب غدار!!'")

        # 2. حساب منطق المغرية لو زارت ذيب
        if temptress_target and game.players.get(temptress_target) == "الذيب":
            # تموت المغرية فوراً مع الذيب
            temptress_player = [p for p, r in game.players.items() if r == "المغرية" and p in game.alive_players]
            if temptress_player:
                dead_this_night.append(temptress_player[0])
                await game.channel.send("💃 **المغرية زارت شخص غلط وطلعت هويته ذيب! ماتت من الصدمة والخوف بجانبه!**")

        # إزالة الأموات من قائمة الأحياء
        for d in set(dead_this_night):
            if d in game.alive_players:
                game.alive_players.remove(d)

        # شيك هل انتهى الجيم بفوز أحد؟
        win = game.check_win()
        if win:
            await announce_win(game, win)
            break

        # ----------------------------------
        # مرحلة النهار والتصويت (Day Phase)
        # ----------------------------------
        game.votes.clear()
        
        if dead_this_night:
            names = ", ".join([d.mention for d in set(dead_this_night)])
            death_announcement = f"💀 **أصبحنا وأصبح الملك لله، قمنا ولقينا جنازات في القرية:**\nالمقتولين: {names}\n📌 {random.choice(JOKES_DEATH)}"
        else:
            death_announcement = "🌅 **يا فتاح يا عليم يا رزاق يا كريم! نامت القرية وقامت بسلام وما مات ولا واحد هالليلة!**"

        day_embed = discord.Embed(
            title=f"☀️ النهار والجلد - اليوم {day_number}", 
            description=f"{death_announcement}\n\n📢 **الحين شات العام مفتوح للكل! ناقشوا واحجروا لبعض وافتحوا التصويت لطرد الذيب!**\n\n⏳ **وقت التصويت والمناقشة:** 60 ثانية.", 
            color=discord.Color.gold()
        )
        day_view = DayPhaseView(game)
        day_msg = await game.channel.send(embed=day_embed, view=day_view)

        await asyncio.sleep(60) # انتظار دقيقة كاملة للنقاش والجلد

        for child in day_view.children:
            child.disabled = True
        await day_msg.edit(view=day_view)

        # حساب نتائج التصويت النهائي للقرية
        vote_counts = {}
        for voter, data in game.votes.items():
            if data["target"] != "skip":
                t_id = int(data["target"])
                vote_counts[t_id] = vote_counts.get(t_id, 0) + data["weight"]

        if vote_counts:
            highest_vote_id = max(vote_counts, key=vote_counts.get)
            kicked_player = discord.utils.get(game.alive_players, id=highest_vote_id)
            
            if kicked_player:
                game.alive_players.remove(kicked_player)
                await game.channel.send(f"⚖️ **حكم المحكمة العليا للقرية:** بعد تصويت الشعب والجلد، تقرر إعدام المشرّد {kicked_player.mention}! (وكان دوره السري: **{game.players[kicked_player]}**)")
        else:
            await game.channel.send("🤷‍♂️ شعب مسالم؛ ما حد صوّت على أحد أو الأغلب سوى سكيب.. عدى اليوم بدون مقاصل وبدون دم!")

        # شيك على الفوز مجدداً
        win = game.check_win()
        if win:
            await announce_win(game, win)
            break
            
        day_number += 1

async def announce_win(game: GameSession, winner: str):
    if winner == "wolves":
        embed = discord.Embed(title="🐺 انتصار ساحق ومخيف للذيابة!", description=random.choice(WIN_WOLVES), color=discord.Color.red())
    else:
        embed = discord.Embed(title="🧑‍🌾 القرويين داسوا على أذناب الذيابة!", description=random.choice(WIN_VILLAGERS), color=discord.Color.green())
        
    roles_msg = "\n".join([f"{p.mention} كان دوره: **{role}**" for p, role in game.players.items()])
    embed.add_field(name="📋 كشف المستور (أدوار الكل الحقيقية):", value=roles_msg, inline=False)
    
    await game.channel.send(embed=embed)

# ==========================================
# 7. أوامر التشغيل الأساسية للبوت
# ==========================================

class WerewolfBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=discord.Intents.all())

    async def setup_hook(self):
        await self.tree.sync()
        print(f"🤖 {self.user} بوت لعبة الذيب جاهز للفعاليات ومكتمل الأنظمة!")

bot = WerewolfBot()

@bot.tree.command(name="الذيب", description="🐺 تشغيل لعبة الذيب والذكاء الجماعية في السيرفر")
async def start_wolf_game(interaction: discord.Interaction):
    view = GameLobby(host=interaction.user)
    await interaction.response.send_message(embed=view.generate_embed(), view=view)

# حط التوكن حقك هنا وادعس
# bot.run("MTUwNTU2ODgzNzI1MTM2NzAwNA.GWPRIp.Nd0YAy-yPtscMgdG90iaZMyRyZwPMqnBrQY7qY")