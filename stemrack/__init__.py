"""Stemrack: split a song into its stems, read its key and tempo per section, turn it into MIDI."""

__version__ = "1.4.0"

#: Track order everywhere: files, mixer, MIDI.
STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")
SR = 44100
