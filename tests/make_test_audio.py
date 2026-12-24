"""Generate French-speech test 'episodes' with espeak-ng + mbrola voices.

Used only because the cloud machine that built this prototype could not reach podcast
hosts. On a normal machine, test with real episodes from RSS instead (see README).

Each fake podcast has its own voices and its own intro jingle (same jingle in every
episode, like real shows), which is a realistic trap for the matcher.

  python tests/make_test_audio.py OUT_DIR
"""
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

SR = 16000

SUJETS = ["l'entrepreneuriat", "la tech en Afrique de l'Ouest", "le marché de l'immobilier", "la musique urbaine",
          "le football local", "la santé mentale", "l'agriculture", "le mobile money", "l'éducation",
          "les startups", "la cuisine ivoirienne", "le cinéma", "la politique monétaire", "les réseaux sociaux",
          "le transport urbain", "l'énergie solaire", "la mode", "le commerce en ligne", "la littérature",
          "les voyages", "la finance personnelle", "l'intelligence artificielle", "le recrutement"]
VILLES = ["Abidjan", "Dakar", "Bamako", "Lomé", "Cotonou", "Ouagadougou", "Paris", "Montréal", "Douala",
          "Conakry", "Niamey", "Libreville", "Kinshasa", "Marseille", "Lyon", "Bruxelles"]
PRENOMS = ["Awa", "Moussa", "Fatou", "Ibrahim", "Aminata", "Koffi", "Mariam", "Sékou", "Clarisse", "Yao",
           "Ousmane", "Nadia", "Jean-Marc", "Salif", "Aïcha", "Thierry", "Ramatou", "Didier", "Binta"]
VERBES = ["lancer", "financer", "construire", "réparer", "vendre", "expliquer", "comprendre", "organiser",
          "développer", "tester", "améliorer", "partager", "défendre", "changer"]
OBJETS = ["une boutique", "une application", "un restaurant", "une école", "une plateforme", "un festival",
          "une coopérative", "un studio", "une marque", "un réseau", "une agence", "un atelier", "un média"]
ADJ = ["incroyable", "compliqué", "passionnant", "risqué", "nouveau", "essentiel", "fragile", "solide",
       "surprenant", "rentable", "difficile", "magnifique", "urgent"]
TEMPLATES = [
    "Aujourd'hui on parle de {s}, et franchement c'est un sujet {a}.",
    "Quand {p} est arrivé à {v} en {y}, il n'avait que {n} francs en poche.",
    "Moi je pense que pour {vb} {o}, il faut d'abord écouter les gens.",
    "Est-ce que tu peux nous raconter comment tu as commencé à {vb} {o} à {v} ?",
    "Alors, au début, c'était vraiment {a}, on était {n2} dans une petite pièce.",
    "Le vrai problème avec {s}, c'est que personne ne veut payer pour {o}.",
    "{p} m'a dit un jour : si tu veux {vb} {o}, commence petit.",
    "En {y}, on a fait {n} ventes en un mois, c'était {a}.",
    "Ce qui m'a le plus marqué à {v}, c'est l'énergie des jeunes autour de {s}.",
    "Donc concrètement, combien ça coûte de {vb} {o} aujourd'hui à {v} ?",
    "Il faut compter environ {n} mille francs, plus le loyer, plus les salaires.",
    "Tu sais, {p} et moi on a grandi ensemble à {v}, dans le même quartier.",
    "La leçon que j'en tire, c'est qu'on ne peut pas {vb} {o} tout seul.",
    "Et là, coup de théâtre : le partenaire de {v} se retire au dernier moment.",
    "Honnêtement, {s} va changer énormément de choses dans les {n2} prochaines années.",
    "On reçoit beaucoup de messages qui nous demandent comment {vb} {o} sans argent.",
    "Je me souviens très bien de ce jour de {y}, il pleuvait sur {v}.",
    "Pour ceux qui nous écoutent depuis {v}, n'hésitez pas à nous écrire.",
    "C'est {a}, parce que {s} touche tout le monde, les jeunes comme les anciens.",
    "Mon conseil pour quelqu'un qui veut {vb} {o} : trouve un mentor comme {p}.",
    "Les chiffres sont clairs : {n} pour cent des projets échouent la première année.",
    "Bon, on va faire une petite pause, et on revient tout de suite avec {p}.",
    "Et toi {p}, qu'est-ce qui t'a donné envie de parler de {s} ?",
    "À {v}, les gens ont adoré {o} dès la première semaine, c'était {a}.",
]


def sentence(rng):
    t = rng.choice(TEMPLATES)
    return t.format(s=rng.choice(SUJETS), a=rng.choice(ADJ), p=rng.choice(PRENOMS), v=rng.choice(VILLES),
                    y=rng.randint(1985, 2025), n=rng.randint(3, 950), n2=rng.randint(2, 15),
                    vb=rng.choice(VERBES), o=rng.choice(OBJETS))


def tts(text, voice, speed, pitch):
    with tempfile.NamedTemporaryFile(suffix=".wav") as f:
        subprocess.run(["espeak-ng", "-v", voice, "-s", str(speed), "-p", str(pitch), "-w", f.name, text],
                       check=True, capture_output=True)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", f.name, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                             check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32)


def jingle(seed, seconds=8.0):
    """Simple synthetic music: chord progression + bass + hi-hat. Same seed -> same jingle."""
    r = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    roots = r.choice([196, 220, 247, 262, 294, 330], size=4)
    out = np.zeros_like(t)
    beat = seconds / 4
    for i, root in enumerate(roots):
        seg = (t >= i * beat) & (t < (i + 1) * beat)
        for ratio in (1, 1.26, 1.5, 2):
            out[seg] += 0.12 * np.sin(2 * np.pi * root * ratio * t[seg]) * np.exp(-2 * (t[seg] - i * beat))
        out[seg] += 0.2 * np.sin(2 * np.pi * root / 2 * t[seg])
    hat_every = int(SR * beat / 4)
    noise = r.standard_normal(len(t)) * 0.08
    env = np.zeros_like(t)
    for k in range(0, len(t), hat_every):
        env[k:k + 400] = np.exp(-np.arange(min(400, len(t) - k)) / 60)
    out += noise * env
    return (out / np.abs(out).max() * 0.6).astype(np.float32)


def episode(rng, voices, intro, target_s):
    parts = [intro, np.zeros(int(0.5 * SR), np.float32)]
    total = sum(len(p) for p in parts) / SR
    turn = 0
    while total < target_s:
        v, sp, pi = voices[turn % len(voices)]
        text = " ".join(sentence(rng) for _ in range(rng.randint(2, 5)))
        a = tts(text, v, sp + rng.randint(-8, 8), pi)
        parts += [a, np.zeros(int(rng.uniform(0.2, 0.7) * SR), np.float32)]
        total += (len(a)) / SR + 0.45
        turn += 1
    return np.concatenate(parts)


def save_mp3(samples, path):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                    "-ar", "44100", "-b:a", "128k", str(path)], input=samples.tobytes(), check=True)


PODCASTS = [
    ("Le Grin Tech", [("mb-fr1", 160, 45), ("mb-fr4", 165, 55)], 11),
    ("Les Bâtisseurs d'Abidjan", [("mb-fr4", 150, 50), ("fr", 170, 40)], 22),
    ("Kamikaze FM", [("fr", 175, 50), ("mb-fr1", 155, 35)], 33),
    ("Parole d'Entrepreneur", [("mb-fr1", 145, 60), ("mb-fr4", 170, 45)], 44),
]


def main(out_dir, minutes=12.0):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for pi, (name, voices, jseed) in enumerate(PODCASTS):
        intro = jingle(jseed)
        n_eps = 4 if pi == 0 else 3       # 4th episode of podcast 0 is held out (never ingested)
        for e in range(n_eps):
            rng = random.Random(1000 * pi + e)
            audio = episode(rng, voices, intro, minutes * 60)
            path = out / f"p{pi}_e{e}.mp3"
            save_mp3(audio, path)
            held_out = (pi == 0 and e == 3)
            manifest.append({"file": path.name, "podcast": name, "title": f"{name} #{e + 1}",
                             "seconds": round(len(audio) / SR, 1), "ingest": not held_out})
            print(path.name, name, f"{len(audio)/SR/60:.1f} min", "(held out)" if held_out else "")
    # a different show/voice entirely, never ingested
    rng = random.Random(999)
    audio = episode(rng, [("mb-fr4", 185, 70)], jingle(99), minutes * 60)
    save_mp3(audio, out / "unknown_show.mp3")
    manifest.append({"file": "unknown_show.mp3", "podcast": "Unknown show", "title": "not in DB",
                     "seconds": round(len(audio) / SR, 1), "ingest": False})
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 12.0)
