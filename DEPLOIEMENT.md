# Déploiement sur Vercel

Vercel n'a pas de disque persistant : les données vont dans **Postgres** (Neon, gratuit).
En local, sans `DATABASE_URL`, l'app utilise SQLite.

1. Mets le dossier sur GitHub (`.venv`, `*.db` sont déjà ignorés).
2. vercel.com → Add New → Project → importe le dépôt (Flask détecté automatiquement).
3. Onglet **Storage** du projet → Create Database → **Neon** (Postgres) → Connect.
   Vercel ajoute `DATABASE_URL` / `POSTGRES_URL` tout seul.
4. Settings → Environment Variables :
   - `ADMIN_PASSWORD` : ton mot de passe organisateur (obligatoire)
   - `SECRET_KEY` : longue chaîne aléatoire (`python3 -c "import secrets;print(secrets.token_hex(32))"`)
   - `ADMIN_USER` (optionnel, défaut `Admin`) : nom d'utilisateur de l'administrateur (mot de passe = `ADMIN_PASSWORD`)
   - `COMPTES` (optionnel) : opérateurs, format `Marie=<hash>;Paul=<hash>` (hash werkzeug : `python -c "from werkzeug.security import generate_password_hash as g; print(g('motdepasse'))"`)
   - `ADMINS` (optionnel) : noms de `COMPTES` ayant les droits d'administrateur, ex. `Julie,President`
   - `DEADLINE` (optionnel) : fin des inscriptions, défaut `2026-12-20T23:59:59` (heure du Cameroun)
   - `NUM_PAIEMENT` : ex. `+237 6XX XXX XXX`
5. Deploy. La table est créée automatiquement au premier accès.

L'app refuse de démarrer sur Vercel si `ADMIN_PASSWORD` / `SECRET_KEY` ne sont pas définis.

Test avant la soirée : inscris-toi, valide, ouvre le billet, scanne-le depuis ton téléphone.
Fais un export Excel la veille et le jour J comme sauvegarde.
