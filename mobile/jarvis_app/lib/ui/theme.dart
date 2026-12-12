// JARVIS's Midnight look, matched to the desktop app.

import 'package:flutter/material.dart';

const bg = Color(0xFF0B1220);
const panel = Color(0xFF111A2E);
const accent = Color(0xFF00D4FF);
const accentDim = Color(0xFF0E7490);
const textColor = Color(0xFFE5F2FF);
const muted = Color(0xFF94A3B8);
const errorColor = Color(0xFFEF4444);

ThemeData jarvisTheme() => ThemeData(
      brightness: Brightness.dark,
      scaffoldBackgroundColor: bg,
      colorScheme: const ColorScheme.dark(primary: accent, secondary: accentDim, surface: panel, error: errorColor),
      appBarTheme: const AppBarTheme(backgroundColor: bg, foregroundColor: textColor, elevation: 0),
      drawerTheme: const DrawerThemeData(backgroundColor: panel),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: panel,
        hintStyle: const TextStyle(color: muted),
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(24), borderSide: BorderSide.none),
        contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(backgroundColor: accentDim, foregroundColor: textColor,
            minimumSize: const Size.fromHeight(48), shape: const StadiumBorder()),
      ),
      textButtonTheme: TextButtonThemeData(style: TextButton.styleFrom(foregroundColor: textColor)),
    );
