from vkbottle import Keyboard, KeyboardButtonColor, Text


def get_main_keyboard() -> str:
    """Главная клавиатура бота (под сообщением)."""
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("📋 Мои списки"), color=KeyboardButtonColor.PRIMARY)
    kb.add(Text("➕ Создать список"), color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


def get_lists_keyboard(wishlists: list) -> str:
    """Клавиатура со списком вишлистов пользователя."""
    kb = Keyboard(one_time=False, inline=False)
    for wl in wishlists:
        kb.add(Text(f"📂 {wl.title}"), color=KeyboardButtonColor.SECONDARY)
        kb.row()
    kb.add(Text("🔙 Назад в меню"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()


def get_wishlist_actions_keyboard(wishlists: list) -> str:
    """Клавиатура внутри открытого вишлиста: добавление подарка, другие списки и выход в меню."""
    kb = Keyboard(one_time=False, inline=False)
    kb.add(Text("🎁 Добавить подарок"), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    for wl in wishlists:
        kb.add(Text(f"📂 {wl.title}"), color=KeyboardButtonColor.SECONDARY)
        kb.row()
    kb.add(Text("🔙 Назад в меню"), color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()