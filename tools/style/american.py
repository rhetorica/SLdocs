#!/usr/bin/env python3
"""Normalise British/Commonwealth spellings to American spellings in our HTML pages.

House style (see meta/html-conventions.md): American spelling, for searchability.

Only prose is touched:
  * text inside <pre>, <code>, <kbd> and <var> elements is left alone;
  * in the <!--sldocs {json} --> metadata, only string values are changed, and
    never those under keys that hold code references (ref, repo, lines, url,
    signature, path, source_name_param);
  * words are matched whole (so identifiers like RlvBehaviourInfo or
    llGroundContour are never touched), in lower case or Capitalised form only
    (ALL-CAPS words are assumed to be constants).

Usage as a library:  from american import americanize_page
Usage as a CLI:      python3 tools/style/american.py FILE_OR_DIR...   (rewrites in place)
"""
import json
import pathlib
import re
import sys

_BASE = {
    # -our
    'behaviour': 'behavior', 'behaviours': 'behaviors', 'behavioural': 'behavioral',
    'colour': 'color', 'colours': 'colors', 'coloured': 'colored', 'colouring': 'coloring',
    'uncoloured': 'uncolored', 'favour': 'favor', 'favours': 'favors', 'favoured': 'favored',
    'favourite': 'favorite', 'favourites': 'favorites', 'honour': 'honor', 'honours': 'honors',
    'honoured': 'honored', 'honouring': 'honoring', 'neighbour': 'neighbor',
    'neighbours': 'neighbors', 'neighbouring': 'neighboring', 'labour': 'labor',
    'rumour': 'rumor', 'armour': 'armor', 'humour': 'humor', 'harbour': 'harbor',
    'vapour': 'vapor', 'flavour': 'flavor', 'odour': 'odor', 'endeavour': 'endeavor',
    # -re
    'centre': 'center', 'centres': 'centers', 'centred': 'centered', 'centring': 'centering',
    'metre': 'meter', 'metres': 'meters', 'centimetre': 'centimeter', 'centimetres': 'centimeters',
    'millimetre': 'millimeter', 'millimetres': 'millimeters', 'kilometre': 'kilometer',
    'kilometres': 'kilometers', 'litre': 'liter', 'litres': 'liters', 'theatre': 'theater',
    'fibre': 'fiber', 'calibre': 'caliber', 'spectre': 'specter', 'sombre': 'somber',
    # -ise / -isation
    'recognise': 'recognize', 'recognised': 'recognized', 'recognises': 'recognizes',
    'recognising': 'recognizing', 'unrecognised': 'unrecognized',
    'realise': 'realize', 'realised': 'realized', 'realises': 'realizes', 'realising': 'realizing',
    'organise': 'organize', 'organised': 'organized', 'organises': 'organizes',
    'organising': 'organizing', 'organisation': 'organization', 'organisations': 'organizations',
    'initialise': 'initialize', 'initialised': 'initialized', 'initialises': 'initializes',
    'initialising': 'initializing', 'initialisation': 'initialization',
    'uninitialised': 'uninitialized',
    'finalise': 'finalize', 'finalised': 'finalized', 'finalises': 'finalizes',
    'serialise': 'serialize', 'serialised': 'serialized', 'serialises': 'serializes',
    'serialising': 'serializing', 'serialisation': 'serialization',
    'deserialise': 'deserialize', 'deserialised': 'deserialized',
    'synchronise': 'synchronize', 'synchronised': 'synchronized', 'synchronises': 'synchronizes',
    'synchronisation': 'synchronization',
    'customise': 'customize', 'customised': 'customized', 'customisation': 'customization',
    'prioritise': 'prioritize', 'prioritised': 'prioritized',
    'minimise': 'minimize', 'minimised': 'minimized', 'minimises': 'minimizes',
    'maximise': 'maximize', 'maximised': 'maximized', 'maximises': 'maximizes',
    'normalise': 'normalize', 'normalised': 'normalized', 'normalises': 'normalizes',
    'normalising': 'normalizing', 'normalisation': 'normalization',
    'optimise': 'optimize', 'optimised': 'optimized', 'optimises': 'optimizes',
    'optimisation': 'optimization', 'optimisations': 'optimizations',
    'utilise': 'utilize', 'utilised': 'utilized', 'emphasise': 'emphasize',
    'emphasised': 'emphasized', 'summarise': 'summarize', 'summarised': 'summarized',
    'apologise': 'apologize', 'authorise': 'authorize', 'authorised': 'authorized',
    'unauthorised': 'unauthorized', 'authorisation': 'authorization',
    'categorise': 'categorize', 'categorised': 'categorized', 'standardise': 'standardize',
    'standardised': 'standardized', 'visualise': 'visualize', 'localise': 'localize',
    'localised': 'localized', 'localisation': 'localization', 'specialise': 'specialize',
    'specialised': 'specialized', 'characterise': 'characterize', 'characterised': 'characterized',
    'memorise': 'memorize', 'randomise': 'randomize', 'randomised': 'randomized',
    'sanitise': 'sanitize', 'sanitised': 'sanitized', 'sanitises': 'sanitizes',
    'sanitising': 'sanitizing', 'capitalise': 'capitalize', 'capitalised': 'capitalized',
    'stabilise': 'stabilize', 'neutralise': 'neutralize', 'penalise': 'penalize',
    'centralise': 'centralize', 'centralised': 'centralized', 'centralises': 'centralizes',
    'anonymise': 'anonymize', 'anonymised': 'anonymized', 'anonymises': 'anonymizes',
    'synthesise': 'synthesize', 'synthesised': 'synthesized', 'synthesises': 'synthesizes',
    'synthesising': 'synthesizing', 'emphasising': 'emphasizing', 'apologised': 'apologized',
    'materialise': 'materialize', 'hierachisation': 'hierarchization',
    'criticise': 'criticize', 'jeopardise': 'jeopardize', 'publicise': 'publicize',
    'tokenise': 'tokenize', 'tokenised': 'tokenized', 'parameterised': 'parameterized',
    'virtualised': 'virtualized', 'personalise': 'personalize', 'personalised': 'personalized',
    'finalisation': 'finalization', 'realisation': 'realization', 'utilisation': 'utilization',
    'visualisation': 'visualization', 'materialised': 'materialized',
    # -yse
    'analyse': 'analyze', 'analysed': 'analyzed', 'analysing': 'analyzing',
    'paralyse': 'paralyze', 'paralysed': 'paralyzed', 'catalyse': 'catalyze',
    # doubled l
    'cancelled': 'canceled', 'cancelling': 'canceling', 'travelled': 'traveled',
    'travelling': 'traveling', 'traveller': 'traveler', 'labelled': 'labeled',
    'labelling': 'labeling', 'modelled': 'modeled', 'modelling': 'modeling',
    'levelled': 'leveled', 'signalled': 'signaled', 'signalling': 'signaling',
    'fuelled': 'fueled', 'totalled': 'totaled', 'marshalled': 'marshaled',
    'channelled': 'channeled', 'tunnelled': 'tunneled', 'dialled': 'dialed',
    'counselling': 'counseling', 'jewellery': 'jewelry', 'fulfil': 'fulfill',
    'fulfils': 'fulfills', 'enrol': 'enroll', 'enrolment': 'enrollment', 'instalment': 'installment',
    # -ence / -ce nouns
    'licence': 'license', 'licences': 'licenses', 'defence': 'defense', 'offence': 'offense',
    'pretence': 'pretense', 'practise': 'practice', 'practised': 'practiced',
    # -ogue
    'dialogue': 'dialog', 'dialogues': 'dialogs', 'catalogue': 'catalog', 'catalogues': 'catalogs',
    'analogue': 'analog',
    # misc
    'grey': 'gray', 'greys': 'grays', 'greyed': 'grayed', 'greyscale': 'grayscale',
    'whilst': 'while', 'amongst': 'among', 'learnt': 'learned', 'spelt': 'spelled',
    'judgement': 'judgment', 'ageing': 'aging', 'artefact': 'artifact', 'artefacts': 'artifacts',
    'programme': 'program', 'programmes': 'programs', 'aluminium': 'aluminum',
    'cheque': 'check', 'plough': 'plow', 'manoeuvre': 'maneuver', 'storey': 'story',
    'acknowledgement': 'acknowledgment', 'skilful': 'skillful', 'wilful': 'willful',
    'mould': 'mold', 'moult': 'molt', 'sceptical': 'skeptical',
}
WORDS = dict(_BASE)
WORDS.update({k[:1].upper() + k[1:]: v[:1].upper() + v[1:] for k, v in _BASE.items()})
WORD_RE = re.compile(r'(?<![A-Za-z0-9_])(' + '|'.join(sorted(map(re.escape, WORDS), key=len, reverse=True)) + r')(?![A-Za-z0-9_])')

# Keys whose values are identifiers (command, parameter, permission or constant
# names, cross-references) rather than prose.
PROTECTED_KEYS = {'ref', 'repo', 'lines', 'url', 'signature', 'path', 'source_name_param',
                  'shared_page', 'page_title_raw', 'name', 'aliases', 'related', 'values',
                  'allowed_values', 'type', 'return_type', 'permissions', 'group_abilities',
                  'command_names', 'other_names_on_page', 'shares_page_with', 'synonym_of',
                  'project', 'kind_raw', 'options', 'forms'}
PROTECTED_ELEMS = re.compile(r'(<(pre|code|kbd|var)\b[^>]*>.*?</\2>|<[^>]+>)', re.S | re.I)


def americanize_text(text):
    return WORD_RE.sub(lambda m: WORDS[m.group(1)], text)


def americanize_html(fragment):
    """Change spelling in text nodes only; leave tags, attributes and code elements alone."""
    out, pos = [], 0
    for m in PROTECTED_ELEMS.finditer(fragment):
        out.append(americanize_text(fragment[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(americanize_text(fragment[pos:]))
    return ''.join(out)


def _walk(value, key=None):
    if isinstance(value, str):
        return value if key in PROTECTED_KEYS else americanize_text(value)
    if isinstance(value, list):
        return [_walk(v, key) for v in value]
    if isinstance(value, dict):
        return {k: _walk(v, k) for k, v in value.items()}
    return value


def americanize_page(page):
    """Apply house spelling to a whole page: metadata string values plus body prose."""
    if not page.startswith('<!--sldocs'):
        return americanize_html(page)
    end = page.index('-->')
    raw = page[len('<!--sldocs'):end]
    meta = json.loads(raw)
    new_meta = _walk(meta)
    if new_meta != meta:
        js = json.dumps(new_meta, indent=2, ensure_ascii=False).replace('--', '\\u002d\\u002d')
        head = '<!--sldocs\n' + js + '\n'
    else:
        head = '<!--sldocs' + raw
    return head + '-->' + americanize_html(page[end + 3:])


def main(paths):
    changed = 0
    for p in paths:
        p = pathlib.Path(p)
        files = sorted(p.glob('*.html')) if p.is_dir() else [p]
        for f in files:
            old = f.read_text(encoding='utf-8')
            new = americanize_page(old)
            if new != old:
                f.write_text(new, encoding='utf-8')
                changed += 1
    print(f'{changed} files changed', file=sys.stderr)


if __name__ == '__main__':
    main(sys.argv[1:])
