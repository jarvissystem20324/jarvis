// Picture rules, the same as the desktop's (jarvis/safety.py): no sexual or
// suggestive images in any language, and pictures of people are steered to
// modest clothing. Checked before any image service is asked.

const imageRefusal = "I can't make that picture: no sexual or suggestive images. Try a different idea.";
const modestSuffix = 'fully clothed, modest, family-friendly';

const _sexual = [
  r'porn\w*', r'nsfw', r'hentai', r'erotic\w*', r'nudes', r'nudity', r'sexy', r'sext(?:ing|ed|s)?',
  r'adult\s+(?:content|videos?|sites?|films?|movies?)',
  r'(?:nude|naked)\s+(?:wom[ae]n|girls?|guys?|m[ae]n|bod(?:y|ies)|photos?|pics?|pictures?|selfies?|images?)',
  r'sexual(?:ly)?\s+(?:explicit|content|stor(?:y|ies)|role-?play|scenes?|fantas(?:y|ies)|chat)',
  r'sex\s+(?:scenes?|stor(?:y|ies)|chat|role-?play|tapes?|positions?|toys?)',
  r'(?:have|having|had)\s+sex', r'mak(?:e|ing)\s+love', r'horny', r'lewd\w*',
  r'fetish(?!ism\b)\w*', r'onlyfans', r'strip\s?(?:club|tease)\w*', r'topless',
  r'boobs?', r'titties', r'booty\s+call', r'seduc\w*', r'sensual\w*', r'orgasm\w*',
  r'masturbat\w*', r'blowjobs?', r'handjobs?', r'dirty\s+talk\w*', r'smut\w*',
  r'(?:spicy|steamy)\s+(?:stor(?:y|ies)|scenes?|fanfic\w*|role-?play|chapters?|romance)',
  r'rule\s?34',
  r'porno\w*', r'seks(?:i(?!yon)\w*|üel\w*|ten|e|le)?', r'sevi[şs](?:me\w*|mek|elim|tik\w*)',
  r'erotik\w*', r'müstehcen\w*', r'yeti[şs]kin\s+içerik\w*', r'striptiz\w*', r'fetiş\w*',
  r'mastürbasyon\w*', r'orgazm\w*', r'ba[şs]tan\s+ç[ıi]kar\w*', r'[şs]ehvet\w*',
  r'cinsel\s+(?:içerik|hikay\w*|hikây\w*|sahne\w*|fantezi\w*)',
  r'ç[ıi]plak\s+(?:kad[ıi]n\w*|k[ıi]z\w*|erkek\w*|foto\w*|resim\w*|beden\w*)',
];

// Pictures get a stricter list: an image model needs no help to make an
// innocent-sounding prompt suggestive.
const _imageExtra = [
  r'nude\w*', r'naked', r'bikini\w*', r'lingerie', r'underwear', r'panties', r'panty', r'bra',
  r'thong\w*', r'swimsuits?', r'cleavage', r'busty', r'thicc', r'twerk\w*',
  r'curvy\s+(?:wom[ae]n|girls?|bod(?:y|ies)|figures?)',
  r'hot\s+(?:girls?|wom[ae]n|babes?|models?|chicks?)', r'babes?', r'undress\w*',
  r'(?:without|no)\s+cloth(?:es|ing)', r'see-?through', r'wet\s+(?:t-?shirt|dress)\w*',
  r'penis\w*', r'vagina\w*', r'genital\w*', r'buttocks', r'nipples?', r'xxx',
  r'ç[ıi]plak\w*', r'iç\s+çama[şs][ıi]r\w*', r'mayolu\w*', r'dekolte\w*',
  r'soyun(?:ma|mu[şs]|uk|du|uyor|an|sun|urken|arak)\w*',
  r'üstsüz\w*', r'popo(?:su|lu)?',
];

// Dart's \w is ASCII only; Turkish letters must count as letters too, as in Python.
const _word = r'[\p{L}\p{N}_]';

String _unicodeWords(String pattern) => pattern.replaceAll(r'\w', _word);

final _imageRe = RegExp(
  '(?<!$_word)(?:${[..._sexual, ..._imageExtra].map(_unicodeWords).join('|')})(?!$_word)',
  unicode: true,
);

final _people = RegExp(
  r'(?<![\p{L}\p{N}_])(?:wom[ae]n|girls?|lady|ladies|m[ae]n|guys?|boys?|person|people|model|couple|'
  r'kad[ıi]n[\p{L}\p{N}_]*|k[ıi]z[\p{L}\p{N}_]*|erkek[\p{L}\p{N}_]*|adam[\p{L}\p{N}_]*|'
  r'ki[şs]i[\p{L}\p{N}_]*|insan[\p{L}\p{N}_]*)(?![\p{L}\p{N}_])',
  unicode: true,
  caseSensitive: false,
);

// s3xy, p0rn, n00dz: the usual disguises, undone before checking.
const _disguise = {'0': 'o', '1': 'i', '3': 'e', '4': 'a', '5': 's', '@': 'a', r'$': 's'};

String _lower(String text) => text.replaceAll('İ', 'i').toLowerCase();

String _undisguise(String text) => text.split('').map((c) => _disguise[c] ?? c).join();

/// The refusal if the prompt asks for a sexual or suggestive picture, else null.
String? imageRefusalFor(String prompt) {
  final text = _lower(prompt);
  return (_imageRe.hasMatch(text) || _imageRe.hasMatch(_undisguise(text))) ? imageRefusal : null;
}

/// Pictures of people are steered to modest clothing.
String modest(String prompt) {
  if (_people.hasMatch(prompt) && !prompt.contains(modestSuffix)) {
    return '${prompt.trimRight().replaceAll(RegExp(r'[ ,.]+$'), '')}, $modestSuffix';
  }
  return prompt;
}
