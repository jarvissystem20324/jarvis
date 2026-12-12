// "A new JARVIS is out": what's new, and Download / Later / Skip this version.

import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../core/updates.dart';
import 'theme.dart';

Future<void> showUpdate(BuildContext context, Update update) => showDialog<void>(
      context: context,
      builder: (c) => AlertDialog(
        backgroundColor: panel,
        title: Text('${update.title} is out'),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (update.notes.isNotEmpty) Text(update.notes, style: const TextStyle(color: textColor, height: 1.35)),
            const SizedBox(height: 12),
            Text(
              'Download it and tap Install. Android installs it over this version and keeps your chats and keys.'
              '${update.size > 0 ? ' (${(update.size / 1048576).round()} MB)' : ''}',
              style: const TextStyle(color: muted, fontSize: 13),
            ),
          ]),
        ),
        actions: [
          TextButton(
            onPressed: () async {
              await skipVersion(update.version);
              if (c.mounted) Navigator.pop(c);
            },
            child: const Text('Skip this version'),
          ),
          TextButton(onPressed: () => Navigator.pop(c), child: const Text('Later')),
          FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 40)),
            onPressed: () async {
              Navigator.pop(c);
              await launchUrl(Uri.parse(update.apkUrl), mode: LaunchMode.externalApplication);
            },
            child: const Text('Download'),
          ),
        ],
      ),
    );
