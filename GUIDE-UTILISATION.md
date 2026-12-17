# Guide d'utilisation — Billetterie « Tout en Blanc 2026 »

Site : https://bt.tilstack.me
Espace organisateurs : https://bt.tilstack.me/admin/login
(le mot de passe est donné séparément par le responsable — ne le partage jamais publiquement)

Le site existe en **français et en anglais** (boutons **FR | EN**) et propose trois fonds au choix (bouton 🎨 : doré, blanc, nuit). Ces boutons sont en haut à droite de chaque page.

## 1. Pour les participants (lien à partager)
1. Ouvrir le site et choisir son **type de billet** :
   - **Billet Standard : 5 000 F CFA**
   - **Billet Comité : 10 000 F CFA**
2. Saisir son **nom et prénom tels qu'on le connaît** (pour éviter toute confusion) et son **téléphone WhatsApp**, puis cliquer sur « Continuer ».
3. Un code **TB-XXXX** s'affiche avec le **montant exact** à payer. Envoyer ce montant en Mobile Money, **au choix** :
   - 🟠 **Orange Money : 688 146 222** (Tcheudeu Nicolaïde)
   - 🔵 **MTN Mobile Money : 682 597 814** (Ange Pascal) — **avec les frais, svp** (ajouter les frais de transfert au montant)
   Mettre le code TB-XXXX dans le motif. Les boutons « Copier le numéro » et « Copier la référence » facilitent la saisie.
4. **Faire une capture d'écran** de la confirmation du paiement (SMS ou écran de l'application), puis l'envoyer par **WhatsApp** à l'un de ces numéros : **682 597 814** ou **693 012 976** (deux boutons sur la page, message déjà prêt : **joindre la capture** avant d'envoyer).
5. Après confirmation, le billet (image avec QR code) est reçu sur WhatsApp, ou apparaît sur la page du code TB-XXXX (bouton « Actualiser »). **Le présenter à l'entrée.**

Aucun billet n'est délivré sans paiement confirmé. Les inscriptions ferment le **dimanche 20 décembre à minuit** (un compte à rebours est affiché sur le site).

## 2. Pour les organisateurs
### Se connecter
Chaque personne a **son propre nom d'utilisateur et son mot de passe** (remis individuellement, à ne pas partager).
1. Ouvrir `/admin/login`.
2. Saisir son nom d'utilisateur et son mot de passe (l'œil 👁 permet de le voir), puis « Entrer ».
3. Le nom d'utilisateur est enregistré dans la colonne **Validé par** pour chaque paiement validé.

**Deux profils :**
- **Opérateur** (validation des paiements) : voir la liste, ajouter, valider un paiement, **annuler une validation**, modifier montant/catégorie, supprimer un participant non payé, scanner, télécharger l'Excel.
- **Administrateur** (l'admin, Julie et President) : tout ce que fait l'opérateur, plus **🧹 Vider la liste** (ce bouton n'existe pas pour les opérateurs).

### Confirmer un paiement
1. Rechercher le code **TB-XXXX** ou le nom/téléphone.
2. Vérifier le SMS de paiement et la **capture d'écran** reçue par WhatsApp (682 597 814 / 693 012 976). La **catégorie** (Standard / Comité) et le **montant** (5 000 / 10 000) sont déjà pré-remplis d'après le billet choisi à l'inscription ; les corriger si le montant réellement reçu est différent.
3. Choisir le mode (MTN / Orange / Espèces), saisir l'ID de transaction si possible, cliquer sur **✔ Payé**.
   Une fenêtre récapitule nom, montant, catégorie et mode : **relire attentivement** avant de confirmer. Une fois validé, le participant **ne peut plus être supprimé**.
4. Cliquer sur **WhatsApp** : le message avec le lien du billet est prêt, il suffit d'envoyer.

### Inscrire quelqu'un qui paie en espèces
Section « Ajouter un participant déjà payé » → nom, téléphone, montant, catégorie → **Créer + billet**.

### Annuler une validation
Sur une ligne **PAYÉ**, **↩ Annuler la validation** demande une confirmation. La personne repasse en « non payé », son **billet est invalidé** et la ligne peut alors être supprimée ou re-validée.

### Corriger un paiement déjà validé
Sur une ligne **PAYÉ**, modifier la catégorie et/ou le montant puis cliquer sur **✎ Modifier**. Le changement apparaît aussi dans l'Excel.

**Réservé à l'administrateur.** Seul l'administrateur voit et peut utiliser ces corrections ; les opérateurs ne les ont pas.

Sur une ligne **NON PAYÉ**, si la personne s'est trompée de billet (Standard au lieu de Comité, par exemple), choisir la bonne catégorie puis cliquer sur **✎ Changer le billet**. La personne reste **non payée**, mais la ligne indique désormais **« À payer : 10 000 F »** (ou 5 000 F), sa page de paiement affiche le bon montant, et la validation sera pré-remplie avec cette catégorie et ce montant.

### Confirmation d'enregistrement
Dès que le participant valide le formulaire, une boîte de dialogue avec un **✔ vert** s'affiche : « Enregistrement effectué ! Ta réservation est bien enregistrée… Inutile de t'inscrire une deuxième fois. » Il clique sur **Continuer** pour voir les étapes de paiement (numéros, référence, capture d'écran par WhatsApp). La boîte ne s'affiche qu'une fois, juste après l'inscription.

### Retrouver son billet (participant)
Sur la page d'accueil, le lien **« Retrouver mon billet »** permet de récupérer son billet à tout moment : le participant saisit sa **référence TB-XXXX** et le **téléphone** utilisé à l'inscription. S'il a oublié sa référence, le lien **« J'ai oublié ma référence »** lui permet de chercher avec son **nom et prénom + téléphone**. Si le paiement est validé, le billet s'affiche ; sinon un message précise qu'il est inscrit mais pas encore validé. Après 10 essais ratés, la recherche est bloquée 10 minutes.

### Date d'inscription
Chaque ligne de la liste indique **« 📅 Inscrit le JJ/MM/AAAA à HH:MM »** (heure du Cameroun). Le fichier Excel contient aussi cette date dans la colonne « Inscrit le ».

### Liste par pages
La liste affiche **15 personnes par page**, classées par ordre alphabétique. En bas de la liste, les boutons **« ← Précédents »** et **« Suivants 15 → »** font défiler les pages, avec l'indication « Page 2 / 5 ». Les filtres (Payés, Non payés, Comité) et la recherche fonctionnent aussi par pages, et après une validation ou une annulation tu restes sur la même page. Le fichier Excel contient toujours **toute** la liste choisie, pas seulement la page affichée.

### Pas de doublon
Le site refuse d'enregistrer deux fois le même **nom** ou le même **numéro de téléphone**, aussi bien à l'inscription que dans « Ajouter un participant déjà payé » (un message l'indique). Le numéro doit être un numéro camerounais : **9 chiffres commençant par 6** (ex. 677 12 34 56) ; l'indicatif +237 est accepté et retiré automatiquement.

### Lire la liste
- Pastille verte **✔ PAYÉ** / rouge **✖ NON PAYÉ**, **★ Comité** pour les billets Comité, **Validé par** (nom de l'opérateur) et **🚪 Entré** avec l'heure.
- Les cartes en haut affichent les totaux (inscrits, payés, caisse, entrés) et le détail Comité / Standard.
- Filtres : Tous / Payés / Non payés / Comité payés, et recherche par nom, téléphone ou référence. Liste classée par ordre alphabétique.
- **Supprimer** n'existe que pour les personnes **non payées** (doublon, faute de frappe). Le bouton disparaît dès que le paiement est validé, pour éviter les erreurs.

### Listes par catégorie (affichage et Excel)
Les filtres de la liste donnent trois vues, avec le nombre de personnes affiché dessous :
- **✔ Payés** : uniquement les personnes qui ont payé ;
- **★ Comité payés** : uniquement les membres du comité qui ont payé ;
- **✖ Non payés** : tous les inscrits qui n'ont pas encore payé.

Le bouton **Fichier Excel** télécharge **la liste affichée** (son libellé indique laquelle). Pour obtenir un fichier « payés », « comité payés » ou « non payés », choisir d'abord le filtre, puis cliquer sur Excel. Sans filtre (Tous), le fichier contient tout le monde.

### Fichier Excel
Bouton **Fichier Excel** : le fichier est généré à chaque clic avec les données à jour. Colonnes : Réf, Nom, Téléphone, Inscrit le, Statut, Catégorie, Montant, Mode, ID transaction, Validé le, Validé par, Code billet, Entré le. Re-télécharger pour obtenir les derniers inscrits.

**Vider la liste** (administrateur) : télécharger d'abord l'Excel de sauvegarde, puis taper **VIDER** (ou **CLEAR** en anglais). Action définitive.

### Le soir de la soirée (entrée)
1. Ouvrir **Scanner à l'entrée** sur un téléphone (autoriser la caméra).
2. Scanner le QR code du billet — ou prendre une photo du QR, ou taper le code à 10 caractères.
3. Si « ✔ Billet valide » : cliquer sur **✅ Valider l'entrée**.
4. « ⚠ Déjà utilisé » ou « ❌ Billet invalide » : refuser l'entrée.

## 3. En cas de problème
- **Le participant a payé mais n'a pas de billet** : vérifier dans `/admin` que son paiement est bien validé (pastille verte), puis renvoyer le lien via **WhatsApp**.
- **Mauvais montant ou mauvaise catégorie** : l'administrateur utilise **✎ Modifier** (payé) ou **✎ Changer le billet** (non payé) sur la ligne.
- **Billet déjà utilisé** : la personne est déjà entrée ; vérifier l'heure indiquée avant de refuser.
- **Doublon** : supprimer la ligne **non payée** en trop.
- **Paiement validé par erreur** : un paiement validé ne se supprime pas. Corriger la catégorie/montant avec **✎ Modifier**, ou cliquer sur **↩ Annuler la validation** (voir plus bas).
- **« Numéro invalide »** : vérifier qu'il y a 9 chiffres et que le numéro commence par 6. **« Ce numéro est déjà enregistré »** : la personne est déjà inscrite (un numéro = une inscription).
- **« Ce nom est déjà enregistré »** : un même nom ne peut être inscrit qu'une seule fois (accents, majuscules et espaces en trop sont ignorés). Pour inscrire une autre personne du même nom, ajouter un élément distinctif (ex. une initiale : « Robinson K. »), ou supprimer l'inscription **non payée** existante si c'est une erreur.
- Contact organisateur : **+237 675-137-234**.
