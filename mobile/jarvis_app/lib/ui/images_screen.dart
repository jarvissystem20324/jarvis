// Image Gen on the phone: describe a picture, pick a shape, and JARVIS makes it
// with the best free engine your keys allow. Earlier pictures are below; tap
// one to see it full screen and share or delete it.

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:share_plus/share_plus.dart';

import '../core/images.dart';
import '../core/store.dart';
import 'theme.dart';

class ImagesScreen extends StatefulWidget {
  const ImagesScreen({super.key, this.prompt = '', this.maker});
  final String prompt;
  final ImageMaker? maker;

  @override
  State<ImagesScreen> createState() => _ImagesScreenState();
}

class _ImagesScreenState extends State<ImagesScreen> {
  late final _prompt = TextEditingController(text: widget.prompt);
  late final ImageMaker _maker = widget.maker ?? ImageMaker();
  String _size = 'Square';
  bool _busy = false;
  String _status = '';
  MadeImage? _latest;
  List<File> _gallery = [];

  @override
  void initState() {
    super.initState();
    _loadGallery();
  }

  Future<void> _loadGallery() async {
    try {
      final files = await ImageMaker.gallery();
      if (mounted) setState(() => _gallery = files);
    } catch (_) {}
  }

  Future<void> _make() async {
    if (_busy) return;
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _status = 'Making your picture… this can take up to a minute.';
    });
    try {
      final made = await _maker.make(_prompt.text, await Store.keys(), size: _size);
      setState(() {
        _latest = made;
        _status = 'Made with ${made.engine}.';
      });
      await _loadGallery();
    } on ImageError catch (e) {
      setState(() => _status = e.message);
    } catch (e) {
      setState(() => _status = "Couldn't make it: $e");
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _view(File file) => Navigator.push(context, MaterialPageRoute(builder: (_) => _Viewer(file))).then((_) {
        if (_latest != null && !_latest!.file.existsSync()) setState(() => _latest = null);
        _loadGallery();
      });

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Image Gen', style: TextStyle(color: accent, fontWeight: FontWeight.bold))),
        body: ListView(padding: const EdgeInsets.all(16), children: [
          TextField(
            key: const Key('image-prompt'),
            controller: _prompt,
            minLines: 2,
            maxLines: 5,
            decoration: const InputDecoration(hintText: 'Describe the picture, e.g. a cat astronaut on the Moon'),
          ),
          const SizedBox(height: 12),
          SegmentedButton<String>(
            segments: [for (final s in imageSizes.keys) ButtonSegment(value: s, label: Text(s))],
            selected: {_size},
            onSelectionChanged: (s) => setState(() => _size = s.first),
          ),
          const SizedBox(height: 12),
          FilledButton.icon(
            key: const Key('generate-image'),
            onPressed: _busy ? null : _make,
            icon: _busy
                ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.auto_awesome),
            label: Text(_busy ? 'Generating…' : 'Generate Image'),
          ),
          if (_status.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Text(_status, style: const TextStyle(color: muted)),
            ),
          if (_latest != null) ...[
            const SizedBox(height: 14),
            GestureDetector(
              onTap: () => _view(_latest!.file),
              child: ClipRRect(borderRadius: BorderRadius.circular(16), child: Image.file(_latest!.file)),
            ),
            const SizedBox(height: 8),
            OutlinedButton.icon(
              onPressed: () => SharePlus.instance.share(ShareParams(files: [XFile(_latest!.file.path)])),
              icon: const Icon(Icons.share),
              label: const Text('Share or save'),
            ),
          ],
          if (_gallery.isNotEmpty) ...[
            const SizedBox(height: 22),
            const Text('Earlier pictures', style: TextStyle(color: accent, fontSize: 16, fontWeight: FontWeight.bold)),
            const SizedBox(height: 10),
            GridView.count(
              crossAxisCount: 3,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 8,
              crossAxisSpacing: 8,
              children: [
                for (final f in _gallery)
                  GestureDetector(
                    onTap: () => _view(f),
                    child: ClipRRect(
                      borderRadius: BorderRadius.circular(12),
                      child: Image.file(f, fit: BoxFit.cover, cacheWidth: 300),
                    ),
                  ),
              ],
            ),
          ],
        ]),
      );
}

class _Viewer extends StatelessWidget {
  const _Viewer(this.file);
  final File file;

  @override
  Widget build(BuildContext context) => Scaffold(
        backgroundColor: Colors.black,
        appBar: AppBar(backgroundColor: Colors.black, actions: [
          IconButton(
            tooltip: 'Share or save',
            icon: const Icon(Icons.share),
            onPressed: () => SharePlus.instance.share(ShareParams(files: [XFile(file.path)])),
          ),
          IconButton(
            tooltip: 'Delete',
            icon: const Icon(Icons.delete_outline),
            onPressed: () async {
              final yes = await showDialog<bool>(
                context: context,
                builder: (c) => AlertDialog(
                  title: const Text('Delete this picture?'),
                  content: const Text("It's removed from this phone. Copies you shared stay where you sent them."),
                  actions: [
                    TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
                    TextButton(onPressed: () => Navigator.pop(c, true), child: const Text('Delete')),
                  ],
                ),
              );
              if (yes == true) {
                await file.delete();
                if (context.mounted) Navigator.pop(context);
              }
            },
          ),
        ]),
        body: Center(child: InteractiveViewer(child: Image.file(file))),
      );
}
