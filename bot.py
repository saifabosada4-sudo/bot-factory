import os
import json
import logging
import asyncio
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice,
    BotCommand
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    PreCheckoutQueryHandler, ContextTypes, filters
)

# -------------------- إعدادات أساسية --------------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID_RAW = os.getenv("ADMIN_ID", "").strip()
ADMIN_IDS = {int(x.strip()) for x in ADMIN_ID_RAW.split(",") if x.strip().isdigit()}
DB_FILE = Path(os.getenv("DB_FILE", "bot_factory_data.json"))
DAILY_REWARD = 10
REFERRAL_REWARD = 20
PROJECT_COST = 5
STAR_PACKS = {
    "small": {"stars": 10, "credits": 100, "title": "100 نقطة"},
    "medium": {"stars": 25, "credits": 300, "title": "300 نقطة"},
    "large": {"stars": 50, "credits": 700, "title": "700 نقطة"},
}
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO
)
log = logging.getLogger("BotFactory")

# -------------------- تخزين بيانات بسيط --------------------
def load_db() -> dict:
    if DB_FILE.exists():
        try:
            data = json.loads(DB_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("users", {})
                data.setdefault("projects", {})
                data.setdefault("banned", [])
                data.setdefault("settings", {"maintenance": False})
                return data
        except Exception:
            log.exception("تعذر قراءة قاعدة البيانات؛ سيتم إنشاء قاعدة جديدة.")
    return {"users": {}, "projects": {}, "banned": [], "settings": {"maintenance": False}}

DB = load_db()

def save_db() -> None:
    temp = DB_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(DB, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(DB_FILE)

def user_key(user_id: int) -> str:
    return str(user_id)

def ensure_user(tg_user) -> dict:
    uid = user_key(tg_user.id)
    if uid not in DB["users"]:
        DB["users"][uid] = {
            "id": tg_user.id,
            "name": tg_user.full_name or "مستخدم",
            "username": tg_user.username or "",
            "credits": 20,
            "joined": datetime.now(timezone.utc).isoformat(),
            "last_daily": "",
            "referred_by": None,
            "referrals": 0,
            "banned": False
        }
    else:
        DB["users"][uid]["name"] = tg_user.full_name or DB["users"][uid].get("name", "مستخدم")
        DB["users"][uid]["username"] = tg_user.username or ""
    return DB["users"][uid]

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

def is_banned(user_id: int) -> bool:
    return user_key(user_id) in DB.get("banned", [])

def main_menu() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton("➕ إنشاء مشروع", callback_data="new_project"),
         InlineKeyboardButton("📁 ملفاتي", callback_data="my_projects")],
        [InlineKeyboardButton("🧩 قوالب البوتات", callback_data="templates"),
         InlineKeyboardButton("🧠 المساعد الذكي", callback_data="assistant")],
        [InlineKeyboardButton("⭐ النقاط والنجوم", callback_data="wallet"),
         InlineKeyboardButton("🎁 المكافأة اليومية", callback_data="daily")],
        [InlineKeyboardButton("👥 دعوة صديق", callback_data="referral"),
         InlineKeyboardButton("👤 حسابي", callback_data="profile")],
        [InlineKeyboardButton("📚 دليل الاستخدام", callback_data="help"),
         InlineKeyboardButton("📞 الدعم", callback_data="support")],
    ]
    return InlineKeyboardMarkup(rows)

def admin_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 الإحصائيات", callback_data="adm_stats"),
         InlineKeyboardButton("📣 رسالة جماعية", callback_data="adm_broadcast")],
        [InlineKeyboardButton("➕ إضافة نقاط", callback_data="adm_addpoints"),
         InlineKeyboardButton("🚫 حظر مستخدم", callback_data="adm_ban")],
        [InlineKeyboardButton("✅ فك حظر", callback_data="adm_unban"),
         InlineKeyboardButton("🛠 حالة الصيانة", callback_data="adm_maintenance")],
        [InlineKeyboardButton("📁 عدد المشاريع", callback_data="adm_projects"),
         InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")],
    ])

async def safe_edit(query, text: str, keyboard=None, parse_mode=None):
    try:
        await query.edit_message_text(text, reply_markup=keyboard, parse_mode=parse_mode)
    except Exception:
        await query.message.reply_text(text, reply_markup=keyboard, parse_mode=parse_mode)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = ensure_user(update.effective_user)
    # رابط الإحالة: /start ref_123456
    if context.args and context.args[0].startswith("ref_"):
        try:
            inviter_id = int(context.args[0][4:])
            if inviter_id != update.effective_user.id and not user.get("referred_by"):
                inviter = DB["users"].get(user_key(inviter_id))
                if inviter:
                    inviter["credits"] = int(inviter.get("credits", 0)) + REFERRAL_REWARD
                    inviter["referrals"] = int(inviter.get("referrals", 0)) + 1
                    user["referred_by"] = inviter_id
                    await context.bot.send_message(
                        inviter_id, f"🎉 انضم صديق عن طريق رابطك! حصلت على {REFERRAL_REWARD} نقطة."
                    )
        except (ValueError, TypeError):
            pass
    save_db()
    if is_banned(update.effective_user.id):
        await update.message.reply_text("تم إيقاف استخدام حسابك. تواصل مع الدعم إذا كنت تعتقد أن هذا خطأ.")
        return
    if DB.get("settings", {}).get("maintenance") and not is_admin(update.effective_user.id):
        await update.message.reply_text("🛠 البوت تحت الصيانة حاليًا. حاول لاحقًا.")
        return
    await update.message.reply_text(
        "🏭 *مرحبًا بك في Bot Factory!*\n\n"
        "أنشئ مشروع بوت، اختر قالبًا، واحفظ ملفاتك ومشاريعك في مكان واحد.\n"
        "ابدأ من الأزرار بالأسفل 👇",
        reply_markup=main_menu(), parse_mode=ParseMode.MARKDOWN
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "📚 *قائمة الأوامر الرئيسية*\n\n"
        "/start — فتح القائمة الرئيسية\n"
        "/menu — القائمة الرئيسية\n"
        "/profile — حسابك ورصيدك\n"
        "/projects — مشاريعك المحفوظة\n"
        "/daily — المكافأة اليومية\n"
        "/referral — رابط دعوة الأصدقاء\n"
        "/admin — لوحة الإدارة (للمدير فقط)\n"
        "/help — المساعدة\n\n"
        "ملاحظة: النسخة الحالية تنشئ وتحفظ مواصفات المشاريع والقوالب. "
        "توليد كود كامل ونشر بوتات العملاء تلقائيًا يحتاجان إعداد خدمات إضافية."
    )
    await update.effective_message.reply_text(text, parse_mode=ParseMode.MARKDOWN)

async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ensure_user(update.effective_user); save_db()
    await update.effective_message.reply_text("🏭 القائمة الرئيسية:", reply_markup=main_menu())

async def profile_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = ensure_user(update.effective_user); save_db()
    await update.effective_message.reply_text(
        f"👤 *حسابك في Bot Factory*\n\n"
        f"🆔 `{update.effective_user.id}`\n"
        f"⭐ رصيد النقاط: *{u['credits']}*\n"
        f"👥 الدعوات الناجحة: *{u['referrals']}*\n"
        f"📁 مشاريعك: *{len(DB['projects'].get(user_key(update.effective_user.id), []))}*",
        parse_mode=ParseMode.MARKDOWN
    )

async def projects_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_projects(update.effective_message, update.effective_user.id)

async def show_projects(message, uid: int):
    projects = DB["projects"].get(user_key(uid), [])
    if not projects:
        await message.reply_text("📁 لا توجد مشاريع محفوظة حتى الآن.\nاضغط «إنشاء مشروع» للبدء.", reply_markup=main_menu())
        return
    lines = ["📁 *مشاريعك المحفوظة:*"]
    for i, p in enumerate(projects, 1):
        lines.append(f"{i}. *{p.get('name','مشروع بدون اسم')}* — {p.get('type','غير محدد')}")
    await message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN, reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("🗑 حذف مشروع", callback_data="delete_project")],
        [InlineKeyboardButton("⬅️ رجوع", callback_data="home")]
    ]))

async def daily_reward(query, user):
    today = datetime.now(timezone.utc).date().isoformat()
    if user.get("last_daily") == today:
        await safe_edit(query, "🎁 حصلت على مكافأتك اليومية بالفعل. ارجع غدًا!", main_menu())
        return
    user["last_daily"] = today
    user["credits"] = int(user.get("credits", 0)) + DAILY_REWARD
    save_db()
    await safe_edit(query, f"🎉 حصلت على {DAILY_REWARD} نقاط!\nرصيدك الآن: {user['credits']} نقطة.", main_menu())

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    uid = query.from_user.id
    user = ensure_user(query.from_user)
    if is_banned(uid):
        await safe_edit(query, "تم إيقاف استخدام حسابك.")
        return
    data = query.data

    if data == "home":
        await safe_edit(query, "🏭 القائمة الرئيسية:", main_menu())
    elif data == "new_project":
        context.user_data["awaiting"] = "project_name"
        await safe_edit(query, "➕ *إنشاء مشروع جديد*\n\nأرسل اسم المشروع الآن:", None, ParseMode.MARKDOWN)
    elif data == "templates":
        await safe_edit(query, "🧩 *اختر قالب البوت:*", InlineKeyboardMarkup([
            [InlineKeyboardButton("🛒 متجر إلكتروني", callback_data="tpl_store")],
            [InlineKeyboardButton("🤖 مساعد ذكاء اصطناعي", callback_data="tpl_ai")],
            [InlineKeyboardButton("🎧 خدمة عملاء", callback_data="tpl_support")],
            [InlineKeyboardButton("📚 تعليمي واختبارات", callback_data="tpl_edu")],
            [InlineKeyboardButton("👥 إدارة مجموعات", callback_data="tpl_group")],
            [InlineKeyboardButton("⬅️ رجوع", callback_data="home")]
        ]))
    elif data.startswith("tpl_"):
        types = {
            "tpl_store": "متجر إلكتروني", "tpl_ai": "مساعد ذكاء اصطناعي",
            "tpl_support": "خدمة عملاء", "tpl_edu": "بوت تعليمي",
            "tpl_group": "إدارة مجموعات"
        }
        context.user_data["new_project_type"] = types.get(data, "بوت مخصص")
        context.user_data["awaiting"] = "template_name"
        await safe_edit(query, f"✅ اخترت قالب: *{context.user_data['new_project_type']}*\n\nأرسل اسم المشروع:", None, ParseMode.MARKDOWN)
    elif data == "my_projects":
        await safe_edit(query, "📁 هذه مشاريعك المحفوظة:", None)
        await show_projects(query.message, uid)
    elif data == "delete_project":
        projects = DB["projects"].get(user_key(uid), [])
        if not projects:
            await safe_edit(query, "لا توجد مشاريع لحذفها.", main_menu()); return
        buttons = [[InlineKeyboardButton(f"🗑 {p.get('name','مشروع')}", callback_data=f"del_{i}")]
                   for i, p in enumerate(projects)]
        buttons.append([InlineKeyboardButton("⬅️ رجوع", callback_data="my_projects")])
        await safe_edit(query, "اختر المشروع الذي تريد حذفه:", InlineKeyboardMarkup(buttons))
    elif data.startswith("del_"):
        try:
            idx = int(data.split("_", 1)[1])
            projects = DB["projects"].get(user_key(uid), [])
            if 0 <= idx < len(projects):
                removed = projects.pop(idx); save_db()
                await safe_edit(query, f"🗑 تم حذف المشروع: {removed.get('name','مشروع')}", main_menu())
            else:
                await safe_edit(query, "المشروع غير موجود.", main_menu())
        except ValueError:
            await safe_edit(query, "طلب غير صالح.", main_menu())
    elif data == "assistant":
        await safe_edit(query, "🧠 *المساعد الذكي*\n\nفي هذه النسخة يمكنك حفظ فكرة مشروعك. ربط نموذج ذكاء اصطناعي لتوليد الكود سيتم بعد إضافة مفتاح API وإعداد حدود الاستخدام.", InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ ابدأ مشروعًا", callback_data="new_project")],
            [InlineKeyboardButton("⬅️ رجوع", callback_data="home")]
        ]), ParseMode.MARKDOWN)
    elif data == "wallet":
        await safe_edit(query, f"⭐ *محفظتك*\n\nرصيدك: *{user['credits']} نقطة*\n\nالنقاط الداخلية ليست نجوم Telegram. يمكنك شراء باقات النقاط بالنجوم من الزر التالي.", InlineKeyboardMarkup([
            [InlineKeyboardButton("⭐ شراء 100 نقطة — 10 نجوم", callback_data="buy_small")],
            [InlineKeyboardButton("⭐ شراء 300 نقطة — 25 نجمة", callback_data="buy_medium")],
            [InlineKeyboardButton("⭐ شراء 700 نقطة — 50 نجمة", callback_data="buy_large")],
            [InlineKeyboardButton("⬅️ رجوع", callback_data="home")]
        ]), ParseMode.MARKDOWN)
    elif data.startswith("buy_"):
        pack = STAR_PACKS.get(data.replace("buy_", ""))
        if not pack:
            await safe_edit(query, "الباقة غير متاحة.", main_menu()); return
        await context.bot.send_invoice(
            chat_id=uid, title=f"باقة {pack['title']}",
            description=f"إضافة {pack['credits']} نقطة إلى محفظتك في Bot Factory.",
            payload=f"credits:{data.replace('buy_', '')}:{uid}",
            currency="XTR", prices=[LabeledPrice(pack["title"], pack["stars"])]
        )
    elif data == "daily":
        await daily_reward(query, user)
    elif data == "referral":
        me = await context.bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{uid}"
        await safe_edit(query, f"👥 *دعوة الأصدقاء*\n\nشارك الرابط التالي. تحصل على {REFERRAL_REWARD} نقطة عند انضمام صديق جديد:\n\n`{link}`", main_menu(), ParseMode.MARKDOWN)
    elif data == "profile":
        projects_count = len(DB["projects"].get(user_key(uid), []))
        await safe_edit(query, f"👤 *حسابك*\n\n🆔 `{uid}`\n⭐ النقاط: *{user['credits']}*\n👥 الدعوات: *{user['referrals']}*\n📁 المشاريع: *{projects_count}*", main_menu(), ParseMode.MARKDOWN)
    elif data == "help":
        await safe_edit(query, "📚 استخدم الأزرار لإنشاء مشروع وحفظه، أو اكتب /help لعرض الأوامر.", main_menu())
    elif data == "support":
        await safe_edit(query, "📞 للدعم، أرسل رسالة هنا وسيتمكن المدير من متابعتها عند تفعيل نظام التذاكر في إصدار لاحق.", main_menu())
    elif data.startswith("adm_"):
        if not is_admin(uid):
            await safe_edit(query, "هذه القائمة للمدير فقط."); return
        if data == "adm_stats":
            await safe_edit(query, f"📊 *إحصائيات المصنع*\n\nالمستخدمون: {len(DB['users'])}\nالمشاريع: {sum(len(v) for v in DB['projects'].values())}\nالمحظورون: {len(DB['banned'])}", admin_menu(), ParseMode.MARKDOWN)
        elif data == "adm_projects":
            await safe_edit(query, f"📁 إجمالي المشاريع: {sum(len(v) for v in DB['projects'].values())}", admin_menu())
        elif data == "adm_broadcast":
            context.user_data["awaiting"] = "broadcast"
            await safe_edit(query, "📣 أرسل نص الرسالة الجماعية الآن. سيتم إرسالها للمستخدمين المسجلين فقط.")
        elif data == "adm_addpoints":
            context.user_data["awaiting"] = "addpoints"
            await safe_edit(query, "أرسل البيانات بهذا الشكل:\n`USER_ID AMOUNT`", None, ParseMode.MARKDOWN)
        elif data == "adm_ban":
            context.user_data["awaiting"] = "ban"
            await safe_edit(query, "أرسل رقم ID المستخدم المراد حظره:")
        elif data == "adm_unban":
            context.user_data["awaiting"] = "unban"
            await safe_edit(query, "أرسل رقم ID المستخدم المراد فك حظره:")
        elif data == "adm_maintenance":
            DB["settings"]["maintenance"] = not DB["settings"].get("maintenance", False)
            save_db()
            state = "مفعلة" if DB["settings"]["maintenance"] else "متوقفة"
            await safe_edit(query, f"🛠 وضع الصيانة الآن: {state}", admin_menu())
    else:
        await safe_edit(query, "اختيار غير معروف.", main_menu())

async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    user = ensure_user(update.effective_user)
    if is_banned(uid):
        return
    awaiting = context.user_data.get("awaiting")
    text = (update.message.text or "").strip()

    if awaiting in ("project_name", "template_name"):
        if not text or len(text) > 60:
            await update.message.reply_text("اكتب اسمًا من 1 إلى 60 حرفًا.")
            return
        if user["credits"] < PROJECT_COST:
            context.user_data.pop("awaiting", None)
            await update.message.reply_text("رصيدك لا يكفي لإنشاء المشروع. احصل على المكافأة اليومية أو ادعُ صديقًا.", reply_markup=main_menu())
            return
        user["credits"] -= PROJECT_COST
        project_type = context.user_data.pop("new_project_type", "بوت مخصص")
        project = {
            "name": text, "type": project_type,
            "created": datetime.now(timezone.utc).isoformat(),
            "status": "draft",
            "features": ["قائمة رئيسية", "أزرار تفاعلية", "إعدادات المشروع"]
        }
        DB["projects"].setdefault(user_key(uid), []).append(project)
        context.user_data.pop("awaiting", None)
        save_db()
        await update.message.reply_text(
            f"✅ تم إنشاء مشروعك!\n\n📌 الاسم: {text}\n🧩 النوع: {project_type}\n⭐ المتبقي: {user['credits']} نقطة\n\nهذا مشروع محفوظ كمسودة؛ توليد ملفات تشغيل مستقلة ونشرها سيضافان بعد تجهيز خدمة البناء والاستضافة.",
            reply_markup=main_menu()
        )
    elif awaiting == "broadcast" and is_admin(uid):
        context.user_data.pop("awaiting", None)
        sent = failed = 0
        await update.message.reply_text("⏳ بدأت الرسائل الجماعية...")
        for target in list(DB["users"].keys()):
            try:
                await context.bot.send_message(int(target), text)
                sent += 1
                await asyncio.sleep(0.04)
            except Exception:
                failed += 1
        await update.message.reply_text(f"انتهى الإرسال.\n✅ تم: {sent}\n⚠️ تعذر: {failed}", reply_markup=admin_menu())
    elif awaiting == "addpoints" and is_admin(uid):
        context.user_data.pop("awaiting", None)
        try:
            target, amount = map(int, text.split())
            if amount <= 0 or amount > 100000:
                raise ValueError
            target_user = DB["users"].get(user_key(target))
            if not target_user:
                await update.message.reply_text("المستخدم غير مسجل في البوت."); return
            target_user["credits"] += amount; save_db()
            await update.message.reply_text("تمت إضافة النقاط.", reply_markup=admin_menu())
            try:
                await context.bot.send_message(target, f"🎁 أضاف المدير {amount} نقطة إلى رصيدك.")
            except Exception:
                pass
        except Exception:
            await update.message.reply_text("صيغة غير صحيحة. مثال: `123456789 50`", parse_mode=ParseMode.MARKDOWN)
    elif awaiting in ("ban", "unban") and is_admin(uid):
        context.user_data.pop("awaiting", None)
        if not text.isdigit():
            await update.message.reply_text("أرسل رقم ID صحيحًا."); return
        target = int(text); key = user_key(target)
        if awaiting == "ban":
            if key not in DB["banned"]: DB["banned"].append(key)
            if key in DB["users"]: DB["users"][key]["banned"] = True
            msg = "تم حظر المستخدم."
        else:
            DB["banned"] = [x for x in DB["banned"] if x != key]
            if key in DB["users"]: DB["users"][key]["banned"] = False
            msg = "تم فك الحظر."
        save_db(); await update.message.reply_text(msg, reply_markup=admin_menu())
    else:
        await update.message.reply_text("استخدم أزرار القائمة أو /menu لبدء مشروع جديد.", reply_markup=main_menu())

async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ هذه القائمة للمدير فقط.")
        return
    await update.message.reply_text("🛡 *لوحة تحكم المدير*", reply_markup=admin_menu(), parse_mode=ParseMode.MARKDOWN)

async def precheckout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.pre_checkout_query
    await query.answer(ok=True)

async def successful_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payment = update.message.successful_payment
    try:
        _, pack_name, owner = payment.invoice_payload.split(":")
        if int(owner) != update.effective_user.id:
            await update.message.reply_text("تعذر مطابقة عملية الشراء.")
            return
        pack = STAR_PACKS.get(pack_name)
        if not pack:
            await update.message.reply_text("الباقة غير معروفة؛ تواصل مع الدعم.")
            return
        user = ensure_user(update.effective_user)
        user["credits"] += pack["credits"]
        save_db()
        await update.message.reply_text(f"⭐ تمت عملية الدفع بنجاح! أضيفت {pack['credits']} نقطة إلى رصيدك.\nرصيدك الحالي: {user['credits']}.", reply_markup=main_menu())
    except Exception:
        log.exception("خطأ في معالجة دفعة ناجحة")
        await update.message.reply_text("وصلت الدفعة لكن حدث خطأ في تحديث الرصيد. تواصل مع الإدارة واحتفظ بإيصال الدفع.")

async def post_init(app: Application):
    commands = [
        BotCommand("start", "فتح القائمة الرئيسية"),
        BotCommand("menu", "القائمة الرئيسية"),
        BotCommand("profile", "حسابي ورصيدي"),
        BotCommand("projects", "مشاريعي"),
        BotCommand("daily", "المكافأة اليومية"),
        BotCommand("referral", "دعوة صديق"),
        BotCommand("admin", "لوحة الإدارة"),
        BotCommand("help", "المساعدة"),
    ]
    await app.bot.set_my_commands(commands)

def main():
    if not BOT_TOKEN:
        raise RuntimeError("متغير BOT_TOKEN غير موجود في GitHub Secrets.")
    if not ADMIN_IDS:
        raise RuntimeError("متغير ADMIN_ID غير موجود أو غير صحيح في GitHub Secrets.")
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("menu", menu_command))
    app.add_handler(CommandHandler("profile", profile_command))
    app.add_handler(CommandHandler("projects", projects_command))
    app.add_handler(CommandHandler("daily", lambda u, c: daily_command(u, c)))
    app.add_handler(CommandHandler("referral", referral_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(PreCheckoutQueryHandler(precheckout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    log.info("Bot Factory is starting...")
    app.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)

async def daily_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = ensure_user(update.effective_user)
    today = datetime.now(timezone.utc).date().isoformat()
    if user.get("last_daily") == today:
        await update.message.reply_text("🎁 حصلت على مكافأتك اليومية بالفعل. ارجع غدًا.")
        return
    user["last_daily"] = today
    user["credits"] += DAILY_REWARD
    save_db()
    await update.message.reply_text(f"🎉 حصلت على {DAILY_REWARD} نقاط. رصيدك الآن {user['credits']}.")

async def referral_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    me = await context.bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{update.effective_user.id}"
    await update.message.reply_text(f"👥 رابط دعوتك:\n{link}\n\nتكسب {REFERRAL_REWARD} نقطة عند انضمام صديق جديد.")

if __name__ == "__main__":
    main()
