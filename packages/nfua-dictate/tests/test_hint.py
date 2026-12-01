"""The empty-result hint (dictated.empty_hint): whole sentences, no ". " glued after the
muted-microphone question (it read "is it muted?. nfua-dictate --again ...")."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import dictated  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("hint")
quiet = dictated.empty_hint(166.0, -70.0)
loud = dictated.empty_hint(166.0, -20.0)
for name, text in (("quiet microphone", quiet), ("nothing recognised", loud)):
    t.ok(not re.search(r"[.?!:,][.?!:,]", text), name + ": no doubled punctuation", text)
    t.ok(text[0].isupper() and text.endswith("."), name + ": starts with a capital, ends with a full stop", text)
    t.ok("nfua-dictate --again" in text, name + ": tells how to try again", text)
t.ok("is it muted? nfua-dictate" in quiet and "-70 dB" in quiet, "the question keeps its own mark", quiet)
t.ok("166 s of audio. nfua-dictate" in loud, "the length sentence ends with a full stop", loud)
sys.exit(t.finish())
