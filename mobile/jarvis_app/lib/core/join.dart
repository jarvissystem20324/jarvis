// 16.0.4: the same chat continued on more than one device. The same rules as jarvis/history.py on Windows:
// a question with its answer is one turn, and no turn is ever lost.

typedef Message = Map<String, dynamic>;

List<List<Message>> _turns(Object? messages) {
  final turns = <List<Message>>[];
  for (final m in messages is List ? messages : const []) {
    if (m is! Map) continue;
    if (m['role'] == 'user' || turns.isEmpty) turns.add([]);
    turns.last.add(Map<String, dynamic>.from(m));
  }
  return turns;
}

String _key(List<Message> turn) => [for (final m in turn) '${m['role']}\u0000${m['content']}'].join('\u0001');

List<Message> _flat(Iterable<List<Message>> turns) => [for (final t in turns) ...t];

/// Every turn of both, once. Theirs first; mine that they don't have go where they were, or at the end.
List<Message> join(Object? mine, Object? theirs) {
  final b = _turns(theirs);
  final left = [for (final t in b) _key(t)], out = [...b];
  var run = <List<Message>>[];
  var at = 0;
  for (final turn in _turns(mine)) {
    final key = _key(turn);
    if (!left.remove(key)) {
      run.add(turn);
      continue;
    }
    final where = out.indexWhere((t) => _key(t) == key, at);
    if (where < 0) continue; // both have it, in another order
    out.insertAll(where, run);
    at = where + run.length + 1;
    run = [];
  }
  return _flat([...out, ...run]);
}

/// Nothing changed here: take theirs, which may end differently (/retry on the PC). Only keep the old beginning
/// that Windows leaves out of long chats.
List<Message> follow(Object? mine, Object? theirs) {
  final a = _turns(mine), b = _turns(theirs);
  if (b.isEmpty) return _flat(a);
  final keys = [for (final t in a) _key(t)];
  final first = keys.indexOf(_key(b.first));
  if (first >= 0) return _flat([...a.take(first), ...b]);
  return b.any((t) => keys.contains(_key(t))) ? join(mine, theirs) : _flat([...a, ...b]);
}

/// Does [all] end with exactly these messages?
bool endsWith(List<Message> all, Object? last) {
  final tail = _flat(_turns(last));
  if (tail.isEmpty || tail.length > all.length) return false;
  final from = all.length - tail.length;
  for (var i = 0; i < tail.length; i++) {
    if (_key([all[from + i]]) != _key([tail[i]])) return false;
  }
  return true;
}
