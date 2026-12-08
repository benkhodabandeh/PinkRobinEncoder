# gui_panels.py
"""
Widget construction for the main window.

The window has one shared right rail (preview, action bar, queue) and a left
rail that swaps between the guided and advanced workspaces. Guided mode asks
four plain-language questions; advanced mode exposes the full preset catalogue
and every manual control.
"""

from __future__ import annotations

import logging
import os
import tkinter as tk
import weakref
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import customtkinter as ctk

if TYPE_CHECKING:
    from app import App

import a11y
import config
import gui_callbacks

logger = logging.getLogger(__name__)

# Label <-> key maps. CustomTkinter widgets carry display labels; the planner
# works with stable keys, so conversion happens in exactly one place.
RESOLUTION_LABELS = {spec["label"]: key for key, spec in config.EXPORT_RESOLUTIONS.items()}
RESOLUTION_VALUES = [spec["label"] for spec in config.EXPORT_RESOLUTIONS.values()]
QUALITY_LABELS = {spec["label"]: key for key, spec in config.QUALITY_INTENTS.items()}
QUALITY_VALUES = [spec["label"] for spec in config.QUALITY_INTENTS.values()]
SPEED_LABELS = {spec["label"]: key for key, spec in config.SPEED_BUDGETS.items()}
SPEED_VALUES = [spec["label"] for spec in config.SPEED_BUDGETS.values()]
TARGET_LABELS = {spec["label"]: key for key, spec in config.TARGET_MODES.items()}
TARGET_VALUES = [spec["label"] for spec in config.TARGET_MODES.values()]
CODEC_LABELS = {spec["label"]: key for key, spec in config.CODEC_PREFERENCES.items()}
CODEC_VALUES = [spec["label"] for spec in config.CODEC_PREFERENCES.values()]


def resolution_key(app: App) -> str:
    return RESOLUTION_LABELS.get(app.resolution_var.get(), config.DEFAULT_EXPORT_RESOLUTION)


def quality_key(app: App) -> str:
    return QUALITY_LABELS.get(app.simple_quality_var.get(), config.DEFAULT_QUALITY_INTENT)


def speed_key(app: App) -> str:
    if app.mode == "advanced":
        value = app.advanced_speed_var.get()
        return value if value in config.SPEED_BUDGETS else config.DEFAULT_SPEED_BUDGET
    return SPEED_LABELS.get(app.simple_speed_var.get(), config.DEFAULT_SPEED_BUDGET)


def codec_key(app: App) -> str:
    return CODEC_LABELS.get(app.codec_var.get(), config.DEFAULT_CODEC_PREFERENCE)


def target_mode_key(app: App) -> str:
    return TARGET_LABELS.get(app.target_mode_var.get(), config.DEFAULT_TARGET_MODE)


# --- Building blocks -------------------------------------------------------
def _card(parent: ctk.CTkFrame, title: str) -> ctk.CTkFrame:
    """A surface card with a small heading."""
    frame = ctk.CTkFrame(
        parent,
        fg_color=config.Theme.SURFACE,
        corner_radius=config.Theme.CORNER_RADIUS,
        border_width=1,
        border_color=config.Theme.BORDER,
    )
    frame.pack(fill="x", padx=2, pady=(0, config.Theme.SECTION_GAP))
    frame.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(
        frame,
        text=title,
        font=config.Theme.FONT_H2,
        text_color=config.Theme.TEXT_PRIMARY,
        anchor="w",
    ).grid(
        row=0,
        column=0,
        sticky="w",
        padx=config.Theme.CARD_PADDING,
        pady=(12, config.Theme.TITLE_GAP),
    )
    return frame


def _hint_label(parent: ctk.CTkFrame, row: int, text: str = "") -> ctk.CTkLabel:
    label = ctk.CTkLabel(
        parent,
        text=text,
        font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
        anchor="w",
        justify="left",
        wraplength=296,
    )
    label.grid(
        row=row,
        column=0,
        sticky="ew",
        padx=config.Theme.CARD_PADDING,
        pady=(0, 12),
    )
    return label


def _segmented(
    parent: ctk.CTkFrame,
    values: list[str],
    variable: ctk.Variable,
    command: Callable[[str], None],
    row: int,
) -> ctk.CTkSegmentedButton:
    control = ctk.CTkSegmentedButton(
        parent,
        values=values,
        variable=variable,
        command=command,
        height=32,
        font=config.Theme.FONT_BODY,
        corner_radius=config.Theme.CORNER_RADIUS - 2,
        fg_color=config.Theme.SURFACE_LIGHT,
        selected_color=config.Theme.PRIMARY,
        selected_hover_color=config.Theme.PRIMARY_HOVER,
        unselected_color=config.Theme.SURFACE_LIGHT,
        unselected_hover_color=config.Theme.BORDER,
        text_color=config.Theme.TEXT_PRIMARY,
    )
    control.grid(
        row=row,
        column=0,
        sticky="ew",
        padx=config.Theme.CARD_PADDING,
        pady=(0, config.Theme.HINT_GAP),
    )
    return control


def _slider_row(
    app: App,
    parent: ctk.CTkFrame,
    title: str,
    options: list[tuple[Any, str]],
    command: Callable[..., None],
    slider_key: str,
    label_key: str,
    row: int,
) -> None:
    ctk.CTkLabel(
        parent, text=title, font=config.Theme.FONT_SUBTITLE, anchor="w"
    ).grid(
        row=row,
        column=0,
        sticky="w",
        padx=config.Theme.CARD_PADDING,
        pady=(6, 4),
    )

    holder = ctk.CTkFrame(parent, fg_color="transparent")
    holder.grid(
        row=row + 1,
        column=0,
        sticky="ew",
        padx=config.Theme.CARD_PADDING,
        pady=(0, 10),
    )
    holder.grid_columnconfigure(0, weight=1)

    slider = ctk.CTkSlider(
        holder,
        from_=0,
        to=len(options) - 1,
        number_of_steps=len(options) - 1,
        command=lambda value, opts=options: command(app, opts[int(value)][0]),
        fg_color=config.Theme.SURFACE_LIGHT,
        progress_color=config.Theme.PRIMARY,
        button_color=config.Theme.PRIMARY,
        button_hover_color=config.Theme.PRIMARY_HOVER,
        height=16,
    )
    slider.grid(row=0, column=0, sticky="ew")
    app.widget_refs[slider_key] = weakref.ref(slider)

    label = ctk.CTkLabel(
        holder,
        text="",
        font=config.Theme.FONT_BODY,
        text_color=config.Theme.TEXT_SECONDARY,
        width=90,
        anchor="e",
    )
    label.grid(row=0, column=1, padx=(10, 0))
    app.widget_refs[label_key] = weakref.ref(label)


def _icon_button(parent: Any, text: str, command: Callable[[], None], **kwargs) -> ctk.CTkButton:
    return ctk.CTkButton(
        parent,
        text=text,
        command=command,
        font=config.Theme.FONT_BODY,
        corner_radius=config.Theme.CORNER_RADIUS,
        **kwargs,
    )


# --- Top bar ---------------------------------------------------------------
def create_top_bar(app: App, parent: ctk.CTkFrame) -> None:
    padding = config.Theme.PADDING
    parent.grid_columnconfigure(2, weight=1)

    brand = ctk.CTkFrame(parent, fg_color="transparent")
    brand.grid(row=0, column=0, sticky="w", pady=(6, 6))
    ctk.CTkLabel(
        brand,
        text="●",
        font=(config.Theme.FONT_FAMILY, 18),
        text_color=config.Theme.PRIMARY,
    ).pack(side="left", padx=(0, 6))
    ctk.CTkLabel(
        brand,
        text=config.APP_NAME,
        font=config.Theme.FONT_H2,
        text_color=config.Theme.TEXT_PRIMARY,
    ).pack(side="left")
    ctk.CTkLabel(
        brand,
        text=config.APP_VERSION_LABEL,
        font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
    ).pack(side="left", padx=(8, 0))

    mode_switch = ctk.CTkSegmentedButton(
        parent,
        values=["Simple", "Advanced"],
        command=lambda value: gui_callbacks.switch_mode_callback(app, value),
        height=34,
        width=250,
        font=config.Theme.FONT_BUTTON,
        corner_radius=config.Theme.CORNER_RADIUS,
        fg_color=config.Theme.SURFACE,
        selected_color=config.Theme.PRIMARY,
        selected_hover_color=config.Theme.PRIMARY_HOVER,
        unselected_color=config.Theme.SURFACE,
        unselected_hover_color=config.Theme.SURFACE_LIGHT,
        text_color=config.Theme.TEXT_PRIMARY,
    )
    mode_switch.set("Simple")
    mode_switch.grid(row=0, column=1, padx=padding, pady=(6, 6))
    app.widget_refs["mode_switch"] = weakref.ref(mode_switch)

    dest_label = ctk.CTkLabel(
        parent,
        text="Destination: source folder",
        anchor="e",
        font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
    )
    dest_label.grid(row=0, column=2, sticky="e", padx=(padding, 8))
    app.widget_refs["dest_label"] = weakref.ref(dest_label)

    load_button = ctk.CTkButton(
        parent,
        text="Load Video",
        width=130,
        height=34,
        command=lambda: gui_callbacks.load_video_callback(app),
        font=config.Theme.FONT_BUTTON,
        fg_color=config.Theme.PRIMARY,
        hover_color=config.Theme.PRIMARY_HOVER,
        corner_radius=config.Theme.CORNER_RADIUS,
    )
    load_button.grid(row=0, column=3, padx=(0, 6), pady=(6, 6))
    app.widget_refs["load_button"] = weakref.ref(load_button)

    dest_button = ctk.CTkButton(
        parent,
        text="Destination",
        width=110,
        height=34,
        command=lambda: gui_callbacks.select_destination_callback(app),
        font=config.Theme.FONT_BUTTON,
        fg_color=config.Theme.SECONDARY,
        hover_color=config.Theme.SECONDARY_HOVER,
        corner_radius=config.Theme.CORNER_RADIUS,
    )
    dest_button.grid(row=0, column=4, padx=(0, 6), pady=(6, 6))
    app.widget_refs["dest_button"] = weakref.ref(dest_button)

    qc_button = ctk.CTkButton(
        parent,
        text="QC Tool",
        width=100,
        height=34,
        command=lambda: gui_callbacks.open_qc_tool_callback(app),
        font=config.Theme.FONT_BUTTON,
        fg_color="transparent",
        border_width=1,
        border_color=config.Theme.BORDER,
        hover_color=config.Theme.SURFACE_LIGHT,
        corner_radius=config.Theme.CORNER_RADIUS,
    )
    qc_button.grid(row=0, column=5, pady=(6, 6))
    app.widget_refs["qc_button"] = weakref.ref(qc_button)


# --- Guided workspace ------------------------------------------------------
def create_simple_panel(app: App, parent: ctk.CTkFrame) -> None:
    scroll = ctk.CTkScrollableFrame(
        parent,
        fg_color=config.Theme.BACKGROUND,
        corner_radius=0,
        scrollbar_button_color=config.Theme.SURFACE_LIGHT,
        scrollbar_button_hover_color=config.Theme.BORDER,
    )
    scroll.pack(fill="both", expand=True)
    app.widget_refs["simple_panel"] = weakref.ref(scroll)

    intro = ctk.CTkFrame(scroll, fg_color="transparent")
    intro.pack(fill="x", padx=4, pady=(0, 12))
    ctk.CTkLabel(
        intro,
        text="Guided setup",
        font=config.Theme.FONT_H1,
        text_color=config.Theme.TEXT_PRIMARY,
        anchor="w",
    ).pack(anchor="w")
    ctk.CTkLabel(
        intro,
        text="Four answers. The encoder picks every technical detail.",
        font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
        anchor="w",
        justify="left",
        wraplength=320,
    ).pack(anchor="w")

    # Source
    source_card = _card(scroll, "1 · Source")
    source_summary = ctk.CTkLabel(
        source_card,
        text="No video loaded yet.",
        font=config.Theme.FONT_BODY,
        text_color=config.Theme.TEXT_SECONDARY,
        anchor="w",
        justify="left",
        wraplength=310,
    )
    source_summary.grid(row=1, column=0, sticky="ew", padx=config.Theme.CARD_PADDING, pady=(0, 8))
    app.widget_refs["simple_source_label"] = weakref.ref(source_summary)

    source_actions = ctk.CTkFrame(source_card, fg_color="transparent")
    source_actions.grid(row=2, column=0, sticky="ew", padx=config.Theme.CARD_PADDING, pady=(0, 12))
    source_actions.grid_columnconfigure(0, weight=1)
    _icon_button(
        source_actions,
        "Choose video",
        lambda: gui_callbacks.load_video_callback(app),
        height=34,
        fg_color=config.Theme.SURFACE_LIGHT,
        hover_color=config.Theme.BORDER,
    ).grid(row=0, column=0, sticky="ew")

    # Quality
    quality_card = _card(scroll, "2 · Quality")
    _segmented(
        quality_card,
        QUALITY_VALUES,
        app.simple_quality_var,
        lambda value: gui_callbacks.simple_quality_callback(app, value),
        1,
    )
    quality_hint = _hint_label(quality_card, 2)
    app.widget_refs["simple_quality_hint"] = weakref.ref(quality_hint)

    # Time
    speed_card = _card(scroll, "3 · Time available")
    _segmented(
        speed_card,
        SPEED_VALUES,
        app.simple_speed_var,
        lambda value: gui_callbacks.simple_speed_callback(app, value),
        1,
    )
    speed_hint = _hint_label(speed_card, 2)
    app.widget_refs["simple_speed_hint"] = weakref.ref(speed_hint)

    # Output
    output_card = _card(scroll, "4 · Delivery")
    ctk.CTkLabel(
        output_card,
        text="Resolution",
        font=config.Theme.FONT_SUBTITLE,
        anchor="w",
    ).grid(row=1, column=0, sticky="w", padx=config.Theme.CARD_PADDING)
    _segmented(
        output_card,
        RESOLUTION_VALUES,
        app.resolution_var,
        lambda value: gui_callbacks.resolution_callback(app, value),
        2,
    )
    resolution_hint = _hint_label(output_card, 3)
    app.widget_refs["simple_resolution_hint"] = weakref.ref(resolution_hint)

    ctk.CTkLabel(
        output_card,
        text="File size",
        font=config.Theme.FONT_SUBTITLE,
        anchor="w",
    ).grid(row=4, column=0, sticky="w", padx=config.Theme.CARD_PADDING)
    _segmented(
        output_card,
        TARGET_VALUES,
        app.target_mode_var,
        lambda value: gui_callbacks.target_mode_callback(app, value),
        5,
    )
    size_holder = ctk.CTkFrame(output_card, fg_color="transparent")
    size_holder.grid(row=6, column=0, sticky="ew", padx=config.Theme.CARD_PADDING, pady=(0, 8))
    size_holder.grid_columnconfigure(0, weight=1)
    size_entry = ctk.CTkEntry(
        size_holder,
        textvariable=app.target_mb_var,
        placeholder_text="Target size in MB",
        height=32,
        font=config.Theme.FONT_BODY,
        corner_radius=config.Theme.CORNER_RADIUS - 2,
        fg_color=config.Theme.BACKGROUND,
        border_color=config.Theme.BORDER,
    )
    size_entry.grid(row=0, column=0, sticky="ew")
    size_entry.bind(
        "<KeyRelease>", lambda event: gui_callbacks.target_size_entry_callback(app)
    )
    app.widget_refs["simple_size_entry"] = weakref.ref(size_entry)
    app.widget_refs["simple_size_holder"] = weakref.ref(size_holder)
    target_hint = _hint_label(output_card, 7)
    app.widget_refs["simple_target_hint"] = weakref.ref(target_hint)

    # Codec
    codec_card = _card(scroll, "5 · Codec")
    _segmented(
        codec_card,
        CODEC_VALUES,
        app.codec_var,
        lambda value: gui_callbacks.codec_callback(app, value),
        1,
    )
    codec_hint = _hint_label(codec_card, 2)
    app.widget_refs["codec_hint"] = weakref.ref(codec_hint)

    # Plan
    plan_card = _card(scroll, "6 · What will be encoded")
    plan_label = ctk.CTkLabel(
        plan_card,
        text="Load a video to build a plan.",
        font=config.Theme.FONT_BODY,
        text_color=config.Theme.TEXT_PRIMARY,
        anchor="w",
        justify="left",
        wraplength=310,
    )
    plan_label.grid(row=1, column=0, sticky="ew", padx=config.Theme.CARD_PADDING, pady=(0, 4))
    app.widget_refs["plan_label"] = weakref.ref(plan_label)

    plan_note = ctk.CTkLabel(
        plan_card,
        text="",
        font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
        anchor="w",
        justify="left",
        wraplength=310,
    )
    plan_note.grid(row=2, column=0, sticky="ew", padx=config.Theme.CARD_PADDING, pady=(0, 12))
    app.widget_refs["plan_note"] = weakref.ref(plan_note)

    ctk.CTkLabel(
        scroll,
        text="",
        height=8,
        fg_color="transparent",
    ).pack()


# --- Advanced workspace ----------------------------------------------------
def create_advanced_panel(app: App, parent: ctk.CTkFrame) -> None:
    scroll = ctk.CTkScrollableFrame(
        parent,
        fg_color=config.Theme.BACKGROUND,
        corner_radius=0,
        scrollbar_button_color=config.Theme.SURFACE_LIGHT,
        scrollbar_button_hover_color=config.Theme.BORDER,
    )
    scroll.pack(fill="both", expand=True)
    app.widget_refs["advanced_panel"] = weakref.ref(scroll)

    header = ctk.CTkFrame(scroll, fg_color="transparent")
    header.pack(fill="x", padx=4, pady=(0, 12))
    ctk.CTkLabel(
        header,
        text="Studio controls",
        font=config.Theme.FONT_H1,
        text_color=config.Theme.TEXT_PRIMARY,
        anchor="w",
    ).pack(anchor="w")
    ctk.CTkLabel(
        header,
        text="Pick presets, then tune quality, crop and audio.",
        font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
        anchor="w",
        justify="left",
        wraplength=320,
    ).pack(anchor="w")

    _create_metadata_card(app, scroll)
    _create_source_card(app, scroll)
    _create_preset_card(app, scroll, "Standard", config.STANDARD_PRESETS, "preset_buttons")
    _create_preset_card(app, scroll, "Fast", config.FAST_PRESETS, "fast_preset_buttons")
    _create_preset_card(app, scroll, "Workflow", config.WORKFLOW_PRESETS, "workflow_buttons")
    _create_delivery_card(app, scroll)
    _create_options_card(app, scroll)
    _create_tools_card(app, scroll)


def _create_metadata_card(app: App, parent: ctk.CTkFrame) -> None:
    card = _card(parent, "Metadata")
    card.grid_columnconfigure(1, weight=1)
    app.widget_refs["meta_entries"] = {}
    for index, field in enumerate(config.METADATA_USER_FIELDS, start=1):
        ctk.CTkLabel(
            card, text=field.title(), font=config.Theme.FONT_BODY, anchor="w", width=48
        ).grid(
            row=index,
            column=0,
            sticky="w",
            padx=(config.Theme.CARD_PADDING, 8),
            pady=3,
        )
        entry = ctk.CTkEntry(
            card,
            height=30,
            font=config.Theme.FONT_BODY,
            corner_radius=config.Theme.CORNER_RADIUS - 2,
            fg_color=config.Theme.BACKGROUND,
            border_color=config.Theme.BORDER,
        )
        entry.grid(row=index, column=1, sticky="ew", padx=(0, config.Theme.CARD_PADDING), pady=3)
        entry.bind(
            "<KeyRelease>",
            lambda event, name=field: gui_callbacks.metadata_entry_callback(app, event, name),
        )
        app.widget_refs["meta_entries"][field] = weakref.ref(entry)
    ctk.CTkLabel(card, text="", height=6).grid(
        row=len(config.METADATA_USER_FIELDS) + 1, column=0, columnspan=2
    )


def _create_source_card(app: App, parent: ctk.CTkFrame) -> None:
    card = _card(parent, "Source details")
    label = ctk.CTkLabel(
        card,
        text="Load a video to see its properties.",
        font=config.Theme.FONT_BODY,
        text_color=config.Theme.TEXT_SECONDARY,
        anchor="w",
        justify="left",
        wraplength=310,
    )
    label.grid(row=1, column=0, sticky="ew", padx=config.Theme.CARD_PADDING, pady=(0, 12))
    app.widget_refs["source_details_label"] = weakref.ref(label)


def _create_preset_card(
    app: App, parent: ctk.CTkFrame, title: str, presets: dict, ref_key: str
) -> None:
    card = _card(parent, title)
    holder = ctk.CTkFrame(card, fg_color="transparent")
    holder.grid(
        row=1,
        column=0,
        sticky="ew",
        padx=config.Theme.CARD_PADDING - 4,
        pady=(2, 12),
    )
    app.widget_refs[ref_key] = {}

    columns = 2
    for index, preset_id in enumerate(presets):
        holder.grid_columnconfigure(index % columns, weight=1)
        preset = presets[preset_id]
        if preset_id == "THE_JOB":
            button = ctk.CTkButton(
                holder,
                textvariable=app.target_mb_display_var,
                command=lambda p=preset_id: gui_callbacks.preset_button_callback(app, p),
                font=config.Theme.FONT_BODY,
                height=32,
                fg_color="transparent",
                border_width=1,
                border_color=config.Theme.BORDER,
                hover_color=config.Theme.SURFACE_LIGHT,
                text_color=config.Theme.TEXT_PRIMARY,
                corner_radius=config.Theme.CORNER_RADIUS - 4,
            )
            button.bind(
                "<Button-3>",
                lambda event: gui_callbacks.toggle_mb_entry_callback(app),
            )
        else:
            button = ctk.CTkButton(
                holder,
                text=preset["name"],
                command=lambda p=preset_id: gui_callbacks.preset_button_callback(app, p),
                font=config.Theme.FONT_BODY,
                height=32,
                fg_color="transparent",
                border_width=1,
                border_color=config.Theme.BORDER,
                hover_color=config.Theme.SURFACE_LIGHT,
                text_color=config.Theme.TEXT_PRIMARY,
                corner_radius=config.Theme.CORNER_RADIUS - 4,
            )
        description = preset.get("description", "")
        if description:
            button.bind(
                "<Enter>",
                lambda event, text=description: a11y.announce(app, text),
                add="+",
            )
        a11y.add_focus_ring(button)
        button.grid(
            row=index // columns,
            column=index % columns,
            sticky="ew",
            padx=3,
            pady=3,
        )
        app.widget_refs[ref_key][preset_id] = weakref.ref(button)


def _create_delivery_card(app: App, parent: ctk.CTkFrame) -> None:
    card = _card(parent, "Delivery")
    _slider_row(
        app,
        card,
        "Source material",
        list(config.SOURCE_MATERIAL_OPTIONS.items()),
        gui_callbacks.source_material_callback,
        "source_material_slider",
        "source_material_label",
        1,
    )
    _slider_row(
        app,
        card,
        "Quality",
        list(enumerate(config.Quality.LEVELS)),
        gui_callbacks.quality_slider_callback,
        "quality_level_slider",
        "quality_level_label",
        3,
    )
    _slider_row(
        app,
        card,
        "Time budget",
        [(key, spec["label"]) for key, spec in config.SPEED_BUDGETS.items()],
        gui_callbacks.advanced_speed_callback,
        "advanced_speed_slider",
        "advanced_speed_label",
        5,
    )
    ctk.CTkLabel(
        card, text="Export resolution", font=config.Theme.FONT_SUBTITLE, anchor="w"
    ).grid(row=7, column=0, sticky="w", padx=config.Theme.CARD_PADDING, pady=(6, 4))
    _segmented(
        card,
        RESOLUTION_VALUES,
        app.resolution_var,
        lambda value: gui_callbacks.resolution_callback(app, value),
        8,
    )
    hint = _hint_label(card, 9)
    app.widget_refs["advanced_resolution_hint"] = weakref.ref(hint)


def _create_options_card(app: App, parent: ctk.CTkFrame) -> None:
    card = _card(parent, "Options")
    inner = ctk.CTkFrame(card, fg_color="transparent")
    inner.grid(row=1, column=0, sticky="ew", padx=config.Theme.CARD_PADDING, pady=(4, 12))
    inner.grid_columnconfigure((0, 1), weight=1)

    crop_column = ctk.CTkFrame(inner, fg_color="transparent")
    crop_column.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    ctk.CTkLabel(
        crop_column, text="Crop", font=config.Theme.FONT_SUBTITLE, anchor="w"
    ).pack(anchor="w")
    crop_menu = ctk.CTkOptionMenu(
        crop_column,
        variable=app.crop_mode_var,
        values=config.CROP_DETECT_OPTIONS,
        command=lambda choice: gui_callbacks.crop_mode_callback(app, choice),
        height=30,
        corner_radius=config.Theme.CORNER_RADIUS - 2,
        fg_color=config.Theme.SURFACE_LIGHT,
        button_color=config.Theme.SECONDARY,
        button_hover_color=config.Theme.SECONDARY_HOVER,
        font=config.Theme.FONT_BODY,
        dropdown_font=config.Theme.FONT_BODY,
    )
    crop_menu.pack(fill="x", pady=(2, 0))
    app.widget_refs["crop_menu"] = weakref.ref(crop_menu)

    custom_crop_entry = ctk.CTkEntry(
        crop_column,
        textvariable=app.custom_crop_var,
        placeholder_text="w:h:x:y",
        height=30,
        font=config.Theme.FONT_BODY,
        corner_radius=config.Theme.CORNER_RADIUS - 2,
        fg_color=config.Theme.BACKGROUND,
        border_color=config.Theme.BORDER,
    )
    custom_crop_entry.bind(
        "<KeyRelease>", lambda event: gui_callbacks.custom_crop_entry_callback(app)
    )
    app.widget_refs["custom_crop_entry"] = weakref.ref(custom_crop_entry)
    if app.crop_mode_var.get() == "Custom":
        custom_crop_entry.pack(fill="x", pady=(6, 0))

    extras = ctk.CTkFrame(inner, fg_color="transparent")
    extras.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
    ctk.CTkLabel(
        extras, text="Extras", font=config.Theme.FONT_SUBTITLE, anchor="w"
    ).pack(anchor="w")

    for text, variable, ref_key in (
        ("Dual audio mixdown", app.is_downmix_enabled, "downmix_check"),
        ("Save stills", app.is_stills_enabled, "stills_check"),
    ):
        check = ctk.CTkCheckBox(
            extras,
            text=text,
            variable=variable,
            onvalue=True,
            offvalue=False,
            font=config.Theme.FONT_BODY,
            corner_radius=4,
            checkbox_width=18,
            checkbox_height=18,
            fg_color=config.Theme.PRIMARY,
            hover_color=config.Theme.PRIMARY_HOVER,
        )
        check.pack(anchor="w", pady=(6, 0))
        app.widget_refs[ref_key] = weakref.ref(check)


def _create_tools_card(app: App, parent: ctk.CTkFrame) -> None:
    card = _card(parent, "Tools")
    holder = ctk.CTkFrame(card, fg_color="transparent")
    holder.grid(row=1, column=0, sticky="ew", padx=config.Theme.CARD_PADDING, pady=(0, 12))
    holder.grid_columnconfigure(0, weight=1)

    for text, command, ref_key in (
        ("Mux video and audio…", gui_callbacks.mux_callback, "mux_button"),
        ("Encode audio only…", gui_callbacks.audio_only_callback, "audio_only_button"),
    ):
        button = ctk.CTkButton(
            holder,
            text=text,
            command=lambda c=command: c(app),
            height=32,
            font=config.Theme.FONT_BODY,
            fg_color="transparent",
            border_width=1,
            border_color=config.Theme.BORDER,
            hover_color=config.Theme.SURFACE_LIGHT,
            corner_radius=config.Theme.CORNER_RADIUS - 2,
        )
        button.pack(fill="x", pady=2)
        app.widget_refs[ref_key] = weakref.ref(button)


# --- Shared right rail -----------------------------------------------------
def create_preview_panel(app: App, parent: ctk.CTkFrame) -> None:
    container = ctk.CTkFrame(
        parent,
        fg_color=config.Theme.SURFACE,
        corner_radius=config.Theme.CORNER_RADIUS,
        border_width=1,
        border_color=config.Theme.BORDER,
    )
    container.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
    container.grid_rowconfigure(0, weight=1)
    container.grid_columnconfigure(0, weight=1)

    canvas = ctk.CTkCanvas(
        container, highlightthickness=0, background=config.Theme.SURFACE
    )
    canvas.grid(row=0, column=0, sticky="nsew", padx=1, pady=1)
    canvas.bind("<Configure>", lambda event: gui_callbacks.preview_resize_callback(app, event))
    app.widget_refs["preview_canvas"] = weakref.ref(canvas)

    controls = ctk.CTkFrame(container, fg_color="transparent")
    controls.grid(row=1, column=0, sticky="ew", padx=6, pady=(2, 6))
    controls.grid_columnconfigure(1, weight=1)

    for column, text, direction, ref_key in (
        (0, "◀", -1, "prev_button"),
        (3, "▶", 1, "next_button"),
    ):
        button = ctk.CTkButton(
            controls,
            text=text,
            width=42,
            height=30,
            command=lambda d=direction: gui_callbacks.navigate_preview_callback(app, d),
            font=config.Theme.FONT_BODY,
            fg_color=config.Theme.SURFACE_LIGHT,
            hover_color=config.Theme.BORDER,
            corner_radius=config.Theme.CORNER_RADIUS - 4,
        )
        button.grid(row=0, column=column, padx=4)
        app.widget_refs[ref_key] = weakref.ref(button)

    frame_counter = ctk.CTkLabel(
        controls,
        text="",
        anchor="w",
        font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
    )
    frame_counter.grid(row=0, column=1, sticky="ew", padx=12)
    app.widget_refs["frame_counter"] = weakref.ref(frame_counter)

    reload_button = ctk.CTkButton(
        controls,
        text="New frame",
        width=112,
        height=30,
        command=lambda: gui_callbacks.reload_still_callback(app),
        font=config.Theme.FONT_BODY,
        fg_color="transparent",
        border_width=1,
        border_color=config.Theme.BORDER,
        hover_color=config.Theme.SURFACE_LIGHT,
        corner_radius=config.Theme.CORNER_RADIUS - 4,
    )
    reload_button.grid(row=0, column=2, padx=4)
    app.widget_refs["reload_button"] = weakref.ref(reload_button)


def create_control_panel(app: App, parent: ctk.CTkFrame) -> None:
    frame = ctk.CTkFrame(parent, fg_color="transparent")
    frame.grid(row=1, column=0, sticky="ew", pady=(0, 6))
    frame.grid_columnconfigure(0, weight=1)

    estimates = ctk.CTkFrame(
        frame,
        fg_color=config.Theme.SURFACE,
        corner_radius=config.Theme.CORNER_RADIUS,
        border_width=1,
        border_color=config.Theme.BORDER,
    )
    estimates.grid(row=0, column=0, sticky="ew", pady=(0, 6))
    estimates.grid_columnconfigure((0, 1, 2), weight=1)

    labels: dict[str, weakref.ReferenceType] = {}
    for column, key, text in (
        (0, "size", "Est. size  --"),
        (1, "time", "Est. time  --:--:--"),
        (2, "bitrate", "Bitrate  --"),
    ):
        label = ctk.CTkLabel(
            estimates, text=text, font=config.Theme.FONT_BODY, anchor="center"
        )
        label.grid(row=0, column=column, padx=8, pady=7, sticky="ew")
        labels[key] = weakref.ref(label)
    app.widget_refs["estimates_labels"] = labels

    actions = ctk.CTkFrame(frame, fg_color="transparent")
    actions.grid(row=1, column=0, sticky="ew")
    # Balanced weights: the primary action leads, but the row reads evenly.
    actions.grid_columnconfigure(0, weight=2)
    actions.grid_columnconfigure(1, weight=1)
    actions.grid_columnconfigure(2, weight=1)

    encode_button = ctk.CTkButton(
        actions,
        text="Start Encode",
        height=44,
        command=lambda: gui_callbacks.develop_callback(app),
        font=config.Theme.FONT_BUTTON,
        fg_color=config.Theme.PRIMARY,
        hover_color=config.Theme.PRIMARY_HOVER,
        # Keep the primary label legible while the button is disabled.
        text_color_disabled=config.Theme.PRIMARY_TEXT_DISABLED,
        corner_radius=config.Theme.CORNER_RADIUS,
    )
    encode_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
    app.widget_refs["develop_button"] = weakref.ref(encode_button)

    queue_button = ctk.CTkButton(
        actions,
        text="Add to Queue",
        height=44,
        command=lambda: gui_callbacks.add_to_queue_callback(app),
        font=config.Theme.FONT_BUTTON,
        fg_color=config.Theme.SECONDARY,
        hover_color=config.Theme.SECONDARY_HOVER,
        corner_radius=config.Theme.CORNER_RADIUS,
    )
    queue_button.grid(row=0, column=1, sticky="ew", padx=4)
    app.widget_refs["add_queue_button"] = weakref.ref(queue_button)

    cancel_button = ctk.CTkButton(
        actions,
        text="Cancel",
        height=44,
        command=lambda: gui_callbacks.cancel_callback(app),
        font=config.Theme.FONT_BUTTON,
        fg_color="transparent",
        border_width=1,
        border_color=config.Theme.ERROR,
        text_color=config.Theme.ERROR,
        hover_color=config.Theme.SURFACE_LIGHT,
        corner_radius=config.Theme.CORNER_RADIUS,
    )
    cancel_button.grid(row=0, column=2, sticky="ew", padx=(4, 0))
    app.widget_refs["cancel_button"] = weakref.ref(cancel_button)


def create_queue_panel(app: App, parent: ctk.CTkFrame) -> None:
    container = ctk.CTkFrame(
        parent,
        fg_color=config.Theme.SURFACE,
        corner_radius=config.Theme.CORNER_RADIUS,
        border_width=1,
        border_color=config.Theme.BORDER,
    )
    container.grid(row=2, column=0, sticky="nsew")
    container.grid_rowconfigure(1, weight=1)
    container.grid_columnconfigure(0, weight=1)
    app.widget_refs["queue_panel"] = weakref.ref(container)

    ctk.CTkLabel(
        container,
        text="Queue",
        font=config.Theme.FONT_H2,
        anchor="w",
    ).grid(row=0, column=0, sticky="ew", padx=config.Theme.CARD_PADDING, pady=(10, 2))

    queue_frame = ctk.CTkScrollableFrame(
        container,
        fg_color="transparent",
        corner_radius=0,
        scrollbar_button_color=config.Theme.SURFACE_LIGHT,
        scrollbar_button_hover_color=config.Theme.BORDER,
    )
    queue_frame.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 8))
    app.widget_refs["queue_frame"] = weakref.ref(queue_frame)

    empty_state = ctk.CTkFrame(container, fg_color="transparent")
    empty_state.grid(row=1, column=0, sticky="ew", padx=4, pady=(2, 14))
    ctk.CTkLabel(
        empty_state,
        text="Nothing queued yet",
        text_color=config.Theme.TEXT_SECONDARY,
        font=config.Theme.FONT_SUBTITLE,
    ).pack()
    ctk.CTkLabel(
        empty_state,
        text="Add to Queue lines jobs up and encodes them back to back.",
        text_color=config.Theme.TEXT_SECONDARY,
        font=config.Theme.FONT_SMALL,
    ).pack(pady=(2, 0))
    empty_state.grid_remove()
    app.widget_refs["queue_empty_state"] = weakref.ref(empty_state)


def create_status_bar(app: App, parent: ctk.CTkFrame) -> None:
    parent.grid_columnconfigure(1, weight=1)
    padding = config.Theme.PADDING_SMALL

    credit = ctk.CTkLabel(
        parent,
        text=config.COPYRIGHT_TEXT,
        font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
    )
    credit.grid(row=0, column=0, sticky="w", padx=(padding * 2, padding * 2), pady=2)
    app.widget_refs["credit_label"] = weakref.ref(credit)

    separator = ctk.CTkFrame(parent, width=1, height=14, fg_color=config.Theme.BORDER)
    separator.grid(row=0, column=0, sticky="e", padx=(0, 2))

    status = ctk.CTkLabel(
        parent,
        text="Ready.",
        anchor="w",
        font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
    )
    status.grid(row=0, column=1, sticky="ew", padx=padding, pady=3)
    app.widget_refs["status_label"] = weakref.ref(status)

    progress = ctk.CTkFrame(parent, fg_color="transparent")
    progress.grid(row=0, column=2, sticky="e", padx=padding, pady=3)
    progress.grid_remove()
    app.widget_refs["progress_container"] = weakref.ref(progress)

    elapsed = ctk.CTkLabel(
        progress, text="", font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
    )
    elapsed.grid(row=0, column=0, padx=(0, 10))
    app.widget_refs["progress_elapsed_label"] = weakref.ref(elapsed)

    eta = ctk.CTkLabel(
        progress, text="", font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
    )
    eta.grid(row=0, column=1, padx=(0, 10))
    app.widget_refs["progress_eta_label"] = weakref.ref(eta)

    bar = ctk.CTkProgressBar(
        progress,
        width=220,
        height=8,
        corner_radius=4,
        fg_color=config.Theme.SURFACE_LIGHT,
        progress_color=config.Theme.PRIMARY,
    )
    bar.set(0)
    bar.grid(row=0, column=2, padx=(0, 10))
    app.widget_refs["progress_bar"] = weakref.ref(bar)

    percent = ctk.CTkLabel(
        progress, text="", width=44, font=config.Theme.FONT_SMALL,
        text_color=config.Theme.TEXT_SECONDARY,
    )
    percent.grid(row=0, column=3, padx=(0, 8))
    app.widget_refs["progress_text_label"] = weakref.ref(percent)

    version = ctk.CTkLabel(
        parent,
        text=config.APP_VERSION_LABEL,
        font=config.Theme.FONT_TINY,
        text_color=config.Theme.TEXT_SECONDARY,
        fg_color=config.Theme.SURFACE_LIGHT,
        corner_radius=6,
        padx=8,
        pady=1,
    )
    version.grid(row=0, column=3, sticky="e", padx=(0, 4), pady=3)
    app.widget_refs["version_label"] = weakref.ref(version)

    link = ctk.CTkLabel(
        parent,
        text="Project page",
        font=config.Theme.FONT_TINY,
        text_color=config.Theme.PRIMARY,
        cursor="hand2",
    )
    link.grid(row=0, column=4, sticky="e", padx=(0, padding * 2), pady=3)
    link.bind("<Button-1>", lambda event: gui_callbacks.open_project_link_callback(app))
    app.widget_refs["project_link"] = weakref.ref(link)


# --- Queue rendering -------------------------------------------------------
def update_queue_display(app: App) -> None:
    """Redraw the queue list."""
    queue_frame = app._get_widget("queue_frame")
    if not queue_frame:
        return
    for child in queue_frame.winfo_children():
        child.destroy()

    populated = bool(app.batch_queue)
    _size_queue_panel(app, populated)
    empty_state = app._get_widget("queue_empty_state")
    if populated:
        queue_frame.grid()
        if empty_state is not None:
            empty_state.grid_remove()
    else:
        queue_frame.grid_remove()
        if empty_state is not None:
            empty_state.grid()
        return

    for index, job in enumerate(app.batch_queue):
        row = ctk.CTkFrame(
            queue_frame,
            fg_color=config.Theme.SURFACE_LIGHT,
            corner_radius=config.Theme.CORNER_RADIUS - 4,
        )
        row.pack(fill="x", padx=4, pady=3)
        row.grid_columnconfigure(1, weight=1)

        title = (job.get("metadata") or {}).get("title") or os.path.basename(
            job.get("input_file", "Untitled")
        )
        subtitle = _job_subtitle(job)

        info = ctk.CTkFrame(row, fg_color="transparent", cursor="hand2")
        info.grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        for text, font, color in (
            (title, config.Theme.FONT_SUBTITLE, config.Theme.TEXT_PRIMARY),
            (subtitle, config.Theme.FONT_SMALL, config.Theme.TEXT_SECONDARY),
        ):
            label = ctk.CTkLabel(
                info, text=text, font=font, text_color=color, anchor="w"
            )
            label.pack(fill="x")
            label.bind(
                "<Button-1>",
                lambda event, job_id=job["job_id"]: gui_callbacks.reopen_job_callback(
                    app, job_id
                ),
            )

        small = {
            "width": 26,
            "height": 26,
            "font": (config.Theme.FONT_FAMILY, 11),
            "fg_color": "transparent",
            "hover_color": config.Theme.SURFACE,
            "text_color": config.Theme.TEXT_SECONDARY,
        }
        up = ctk.CTkButton(
            row,
            text="▲",
            command=lambda job_id=job["job_id"]: gui_callbacks.move_queue_item_callback(
                app, job_id, -1
            ),
            **small,
        )
        up.grid(row=0, column=0, padx=(8, 0))
        if index == 0:
            up.configure(state="disabled")

        down = ctk.CTkButton(
            row,
            text="▼",
            command=lambda job_id=job["job_id"]: gui_callbacks.move_queue_item_callback(
                app, job_id, 1
            ),
            **small,
        )
        down.grid(row=1, column=0, padx=(8, 0))
        if index == len(app.batch_queue) - 1:
            down.configure(state="disabled")

        remove = ctk.CTkButton(
            row,
            text="✕",
            width=28,
            height=28,
            font=(config.Theme.FONT_FAMILY, 12),
            fg_color="transparent",
            hover_color=config.Theme.ERROR,
            text_color=config.Theme.TEXT_SECONDARY,
            command=lambda job_id=job["job_id"]: gui_callbacks.remove_from_queue_callback(
                app, job_id
            ),
        )
        remove.grid(row=0, rowspan=2, column=2, padx=8)


def _size_queue_panel(app: App, populated: bool) -> None:
    """Let an empty queue hug its content instead of reserving a tall panel."""
    container = app._get_widget("queue_panel")
    if container is None:
        return
    try:
        container.grid_rowconfigure(1, weight=1 if populated else 0)
        container.master.grid_rowconfigure(2, weight=2 if populated else 0)
    except (tk.TclError, AttributeError):
        return


def _job_subtitle(job: dict[str, Any]) -> str:
    if plan := job.get("plan"):
        return (
            f"{plan.get('label', 'Auto')} · {plan.get('target_width')}×"
            f"{plan.get('target_height')}"
        )
    presets = (
        job.get("selected_standard_presets", set())
        | job.get("selected_workflow_presets", set())
        | job.get("selected_fast_presets", set())
    )
    catalogue = config.STANDARD_PRESETS | config.FAST_PRESETS | config.WORKFLOW_PRESETS
    names = sorted(catalogue[pid]["name"] for pid in presets if pid in catalogue)
    return " + ".join(names) if names else "No presets selected"
