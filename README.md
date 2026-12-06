# PortaSplit Thermostat

Thermostat Home Assistant pour la pompe à chaleur Midea PortaSplit. PortaSplit Thermostat ajoute une consigne de pièce, cinq préréglages par mode et un interrupteur iECO. Les commandes passent par le réseau local. [Midea Smart AC](https://github.com/mill1000/midea-ac-py)

## Installation

1. Utilisez Home Assistant **2026.11 ou ultérieur**. Installez et configurez **Midea Smart AC** à partir de son dépôt `mill1000/midea-ac-py`. Vérifiez que vous pouvez commander la PortaSplit depuis l’entité climat créée par cette intégration.
2. Copiez le dossier `custom_components/portasplit_thermostat` dans le dossier `custom_components` de la configuration de Home Assistant, puis redémarrez Home Assistant.
3. Dans **Paramètres → Appareils et services → Ajouter une intégration**, choisissez **PortaSplit Thermostat** et sélectionnez l’entité climat Midea. Choisissez vos sondes si vous en disposez.

Pour une mise à jour manuelle, remplacez le dossier complet de l’intégration, y compris `translations`, puis redémarrez Home Assistant pour charger les nouveaux textes.

**Midea Smart AC est obligatoire.** Home Assistant bloque le chargement de PortaSplit Thermostat si le pilote est absent. La configuration exige aussi une PortaSplit configurée et active dans Midea Smart AC. Le Marketplace peut télécharger les fichiers du thermostat avant le pilote. Installez Midea Smart AC séparément pour ajouter et utiliser le thermostat. [Métadonnées du Marketplace](https://contributors.home-assistant.io/marketplace/reference/hacs-json/)

Pour une installation depuis le Marketplace, ouvrez **Paramètres → Marketplace → Ajouter depuis un lien**, puis choisissez le dépôt personnalisé de PortaSplit Thermostat. [Dépôt à ajouter](https://github.com/TheoLgrd/PortaSplit-Thermostat) · [Guide du Marketplace](https://www.home-assistant.io/integrations/marketplace/#custom-repositories)

## Page de l’intégration

Ouvrez **Paramètres → Appareils et services → Intégrations → PortaSplit Thermostat**, puis cliquez sur **Configurer** pour l’appareil voulu. Chaque page enregistre sa propre catégorie.

```text
Configurer
├── Sondes et régulation
├── Préréglages et Boost · Chaud, Froid, silence avec Nuit
├── Commandes Midea · Priorité, afficheur, bip
├── Pause quotidienne
├── Fenêtres
└── Présence · Interrupteur et action en cas d’absence
```

## Sondes et régulation

- **Intérieur.** Par défaut, le thermostat reprend la température de l’unité intérieure. Une sonde de pièce indépendante est préférable. Le souffle et la proximité de l’échangeur peuvent éloigner la mesure Midea de la température ressentie. Placez la sonde indépendante dans la zone occupée, loin du souffle et du soleil direct.
- **Extérieur.** Par défaut, le thermostat cherche la sonde extérieure exposée par Midea Smart AC. Activez cette entité dans Home Assistant si elle est désactivée. Une sonde indépendante à l’ombre est préférable pour suivre la température extérieure. La mesure est consultable dans l’attribut `outdoor_temperature_c` du thermostat.
- **Consigne.** En chaud et en froid, le thermostat ajoute à la consigne de pièce l’écart entre les deux mesures intérieures. Exemple en chauffage avec une pièce à 19 °C, une Midea qui mesure 22 °C et une consigne de 20 °C. Avec la limite par défaut de 2 °C, la Midea reçoit 22 °C. La correction est réglable de 0 à 4 °C. Sans mesure indépendante valide, le thermostat revient à la consigne directe et affiche la mesure intérieure de la Midea si elle est disponible.
- **Pompe à chaleur.** Les corrections liées à la sonde sont espacées d’au moins deux minutes et limitées à la plage de l’appareil. La pompe à chaleur gère sa modulation et ses cycles. Tant qu’un préréglage natif comme iECO est actif, la Midea garde la main sur sa consigne.

## Commandes de l’appareil

- **Donner la priorité à Home Assistant.** Cette option est désactivée par défaut. Quand elle est activée, le thermostat rétablit le dernier mode et la consigne qu’il a demandés après un changement direct sur la Midea. Un arrêt effectué sur l’appareil est donc suivi d’une remise en marche si le thermostat demande un mode actif. Un arrêt effectué depuis le thermostat annule la reprise. Les pauses programmées et les pauses fenêtre gardent leurs effets. Lorsque cette option est désactivée, le thermostat suit le mode de la Midea et accepte une consigne modifiée sur l’appareil pendant le chauffage ou la climatisation.
- **Affichage de la Midea.** Choisissez **Allumé**, **Éteint** ou **Laisser l’appareil gérer l’affichage**. Le réglage s’applique quand la Midea fonctionne et que Midea Smart AC expose l’interrupteur **Affichage**.

## Préréglages

Ouvrez **Configurer → Préréglages et Boost** pour modifier les consignes en °C. Les valeurs sont distinctes pour le chauffage et la climatisation.

| Préréglage | Identifiant HA | Chauffage | Climatisation |
|---|---|---:|---:|
| Absent | `away` | 16 °C | 29 °C |
| Éco | `eco` | 18 °C | 27 °C |
| Confort | `comfort` | 20 °C | 25 °C |
| Boost | `boost` | 22 °C | 22 °C |
| Nuit | `sleep` | 17 °C | 26 °C |

Un changement de mode utilise la valeur chaude ou froide du même préréglage. Une modification manuelle de la consigne sélectionne `none`. Le thermostat mémorise une consigne manuelle par mode. À l’arrêt, vous pouvez préparer le préréglage ou la consigne du dernier mode chaud ou froid sans démarrer l’appareil. L’action **Allumer** reprend ce dernier mode.

### Boost temporisé

Sélectionnez **Boost** depuis la tuile ou avec `climate.set_preset_mode`. Le compte à rebours commence à la sélection et dure **30 minutes** par défaut. Réglez la durée de 1 à 180 minutes dans **Préréglages et Boost → Durée du Boost**. À l’expiration, le thermostat retrouve le préréglage ou la consigne manuelle précédente. Sélectionner Boost à nouveau relance le compte à rebours. Choisir un autre préréglage ou modifier la consigne met fin au Boost.

L’échéance `boost_until` est accessible dans les attributs du thermostat pendant le Boost. Elle est conservée au redémarrage. Le compte à rebours continue pendant l’arrêt et les pauses.

### Nuit silencieuse

Dans **Préréglages et Boost**, activez **Activer le silence extérieur avec Nuit**. Lorsque le préréglage Nuit est actif et que la Midea fonctionne, le thermostat active le mode silencieux de l’unité extérieure (`out_silent`). Il le coupe en quittant Nuit s’il l’avait lui-même activé. Si la Midea est à l’arrêt à ce moment-là, la commande attend le prochain démarrage. La fonction est facultative et dépend de l’interrupteur **Mode silencieux extérieur** de Midea Smart AC. [Fonctions Midea Smart AC](https://github.com/mill1000/midea-ac-py#device-0xac-features)

### Pause quotidienne

Dans **Configurer → Pause quotidienne**, activez la fonction, puis choisissez les heures de début et de fin. La plage suit le fuseau horaire de Home Assistant et peut traverser minuit, par exemple de **23 h à 2 h**.

La Midea s’arrête au début de la plage et reprend son mode précédent à la fin, avec la consigne alors sélectionnée. Si elle était déjà arrêtée au début, elle reste arrêtée. Un nouveau mode demandé depuis le thermostat pendant la pause est mis en attente. L’action **Éteindre** annule la reprise et la pause fenêtre peut la retarder. L’attribut `scheduled_pause_active` indique si la plage est en cours.

### Pause fenêtre facultative

Dans **Configurer → Fenêtres**, sélectionnez un ou plusieurs capteurs binaires de contact. Laissez ce champ vide pour désactiver la fonction. Un contact doit signaler `on` à l’ouverture et `off` à la fermeture. [Documentation des capteurs binaires Home Assistant](https://www.home-assistant.io/integrations/binary_sensor/)

- Par défaut, après **2 minutes** avec au moins une fenêtre ouverte, le thermostat met la Midea à l’arrêt si elle est en chauffage, climatisation ou Auto. Il reprend le mode mémorisé après **3 minutes** avec toutes les fenêtres fermées. Ces deux délais sont réglables dans **Configurer**.
- Tant que la fermeture de chaque fenêtre reste à confirmer, une pause en cours est maintenue. Un ordre de chauffe ou de climatisation donné pendant la pause est mis en attente. L’action **Éteindre** sur le thermostat annule la reprise. Retirer les capteurs pendant une pause laisse la Midea à l’arrêt.
- L’attribut `window_paused` indique si l’appareil est à l’arrêt avec un mode en attente. Le thermostat affiche ce mode dans `window_resume_mode`.

### Présence facultative

Dans **Configurer → Présence**, choisissez un interrupteur, un auxiliaire Interrupteur (`input_boolean`) ou un capteur binaire. L’état **activé** indique la présence. Laissez le champ vide pour désactiver la fonction.

- **Éteindre la Midea** arrête l’appareil pendant l’absence. Quand le signal repasse à **activé**, le thermostat reprend le mode qu’il avait interrompu. Si la Midea était déjà arrêtée, elle reste arrêtée. Un arrêt demandé depuis le thermostat annule la reprise. La pause quotidienne et la pause fenêtre s’appliquent aussi au retour.
- **Préréglage Absent, Éco, Confort ou Nuit** applique temporairement les consignes du profil sélectionné. Quand la présence revient, le thermostat retrouve le préréglage ou la consigne manuelle précédente. Cette action laisse l’appareil à l’arrêt s’il était déjà arrêté.
- Si le signal devient indisponible pendant l’absence, le thermostat attend une présence confirmée avant de reprendre.

## Tableau de bord

Ajoutez une carte **Tuile** avec l’entité `climate` de **PortaSplit Thermostat**. Activez les fonctions **Température cible**, **Modes CVC**, **Préréglages** et **Oscillation** selon les capacités exposées. Le thermostat permet de choisir **Chauffage**, **Climatisation** et **Arrêt**. **Auto**, **Déshumidification** et **Ventilation** apparaissent si Midea Smart AC les expose et sont gérés directement par l’appareil.

Pour l’**affichage**, ajoutez à côté de la tuile l’interrupteur **Affichage** du périphérique Midea Smart AC, si disponible. Pour le **son**, ouvrez **Configurer → Commandes Midea → Bip de confirmation Midea** sur PortaSplit Thermostat. Le réglage est disponible lorsque le pilote expose cette option. Il recharge Midea Smart AC et prend effet à la prochaine commande climat.

L’interrupteur **iECO** de PortaSplit Thermostat est disponible en mode **Climatisation** si l’appareil annonce cette fonction. Une fois désactivé, la consigne de pièce est reprise lors du prochain ajustement. Les modes d’oscillation sont ceux annoncés par l’appareil.

Exemple de carte à coller dans le tableau de bord. Adaptez les deux identifiants aux entités créées chez vous et activez la fonction d’oscillation si l’appareil la prend en charge.

```yaml
type: vertical-stack
cards:
  - type: tile
    entity: climate.salon
    features:
      - type: target-temperature
      - type: climate-hvac-modes
        style: dropdown
      - type: climate-preset-modes
        style: dropdown
  - type: tile
    entity: switch.salon_ieco
    features:
      - type: toggle
  - type: entities
    entities:
      - type: attribute
        entity: climate.salon
        attribute: outdoor_temperature_c
        name: Extérieur (°C)
```

## Actions et automatisations

Les actions Home Assistant ci-dessous ciblent le **thermostat PortaSplit**. Remplacez `climate.salon` par son identifiant.

```yaml
sequence:
  - action: climate.set_preset_mode
    target:
      entity_id: climate.salon
    data:
      preset_mode: comfort
  - action: climate.set_hvac_mode
    target:
      entity_id: climate.salon
    data:
      hvac_mode: heat
```

| Objectif | Action | Données |
|---|---|---|
| Choisir un mode | `climate.set_hvac_mode` | `hvac_mode: heat`, `cool` ou `off` |
| Éteindre | `climate.turn_off` | |
| Reprendre le dernier mode thermique | `climate.turn_on` | |
| Régler la température | `climate.set_temperature` | `temperature: 20`, dans l’unité de Home Assistant |
| Choisir un préréglage | `climate.set_preset_mode` | `preset_mode: comfort` |
| Lancer le Boost temporisé | `climate.set_preset_mode` | `preset_mode: boost` |
| Piloter l’oscillation | `climate.set_swing_mode` | Un `swing_mode` disponible sur la Midea |
| Activer ou couper iECO | `switch.turn_on` / `switch.turn_off` | Cibler l’interrupteur iECO pendant la climatisation |

## Améliorations possibles

- Exploiter les mesures de puissance disponibles dans Midea Smart AC pour visualiser le coût par préréglage et ajuster les horaires.
