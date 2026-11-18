"""Minimal LLSD-XML reader (map, array, key, string, integer, real, boolean, uuid, undef...)."""
import xml.etree.ElementTree as ET


def _conv(el):
    t = el.tag
    if t == 'map':
        it = iter(el)
        return {k.text or '': _conv(v) for k, v in zip(it, it)}
    if t == 'array':
        return [_conv(c) for c in el]
    if t == 'integer':
        return int(el.text or 0)
    if t == 'real':
        return float(el.text or 0)
    if t == 'boolean':
        return (el.text or '').strip().lower() in ('1', 'true')
    if t == 'undef':
        return None
    return el.text or ''


def load(path):
    root = ET.parse(path).getroot()
    return _conv(root[0])
