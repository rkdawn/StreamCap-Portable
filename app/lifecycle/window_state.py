"""Remember normal desktop dimensions without persisting maximized bounds."""
import math


def valid_dimension(value, minimum):
    try:
        if isinstance(value, bool):
            return None
        number = float(value)
        if math.isfinite(number) and minimum <= number <= 16384:
            return int(number)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def restored_size(config, default_width, default_height, min_width=950, min_height=620):
    fallback = (max(min_width, int(default_width)), max(min_height, int(default_height)))
    if not config.get("remember_window_size", True):
        return fallback
    width = valid_dimension(config.get("window_width"), min_width)
    height = valid_dimension(config.get("window_height"), min_height)
    return (width, height) if width is not None and height is not None else fallback


async def save_window_size(page, app):
    if page.web or not app.settings.user_config.get("remember_window_size", True):
        return
    window = page.window
    if window.maximized or window.minimized or window.full_screen:
        return
    width = valid_dimension(window.width, 950)
    height = valid_dimension(window.height, 620)
    if width is None or height is None:
        return
    config = app.settings.user_config
    if (config.get("window_width"), config.get("window_height")) == (width, height):
        return
    config.update(window_width=width, window_height=height)
    await app.config_manager.save_user_config(config)
