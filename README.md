# EvelonGames Radar

Radar editorial de videojuegos para EvelonGames. Lee RSS y Atom, clasifica las novedades en español y envía alertas con el titular original, enlace, fuente, prioridad, fecha e imagen cuando el feed la facilita. Las reglas distinguen anuncios, lanzamientos, tráilers, actualizaciones, juegos gratis, rumores y oportunidades para guías.

## Activación

1. En Discord, abre **#radar-noticias → Editar canal → Integraciones → Webhooks**. Crea un webhook llamado **EvelonGames Radar** y copia su URL.
2. En GitHub, abre [Secrets de Actions](https://github.com/jiauron90-blip/evelongames-radar/settings/secrets/actions). Pulsa **New repository secret**, usa el nombre `DISCORD_WEBHOOK` y pega la URL únicamente en **Secret**.
3. En [Actions → EvelonGames Radar](https://github.com/jiauron90-blip/evelongames-radar/actions/workflows/radar.yml), pulsa **Run workflow** sobre `main`. El modo `prueba-discord` envía un único aviso de prueba al canal. El modo `simulacion` ejecuta las pruebas y consulta feeds reales sin usar secretos ni enviar mensajes.
4. El modo `radar` ejecuta el seguimiento de inmediato. La primera consulta válida de cada fuente registra su contenido en silencio. A partir de la siguiente consulta, solo las novedades que pasen el filtro generan alertas. El horario automático también activa este proceso.
5. El modo manual `muestra-discord` envía hasta seis noticias recientes al canal principal, con hasta tres por prioridad y una etiqueta de muestra. Usa un historial temporal y puede incluir noticias ya publicadas.

### Canales adicionales

Con solo `DISCORD_WEBHOOK`, todos los avisos llegan a #radar-noticias. Para redirigir avisos, añade uno o varios secretos opcionales con los sufijos `_RUMORES`, `_GRATIS`, `_TRAILERS`, `_ACTUALIZACIONES`, `_OFICIALES`, `_ULTIMA_HORA` o `_PRENSA`. El radar elige un solo destino. Prioriza el canal de categoría, después anuncios y lanzamientos oficiales, después alta prioridad y por último prensa internacional, según corresponda. Si ningún secreto opcional aplica, usa el principal.

## Fuentes y filtros

Edita [sources.json](sources.json) para añadir o quitar feeds públicos verificables. Cada fuente tiene `name`, `url` y `official`. `trailer` permite tratar vídeos de un canal oficial como tráilers cuando el titular no encaja en otra regla.

Steam News y la prensa internacional dan cobertura general. La selección de juegos en Steam incluye The Elder Scrolls Online, Skyrim, Oblivion Remastered, Fallout, Starfield, GTA V Enhanced y una mezcla de RPG, supervivencia, terror e indies. Los canales oficiales de YouTube incluyen Bethesda Softworks, Capcom USA, Square Enix, Ubisoft, Bandai Namco, FromSoftware, CD Projekt Red, Nintendo of America, PlayStation, League of Legends y Rockstar Games. Fortnite se cubre desde otras fuentes cuando hay cambios importantes, como un capítulo nuevo.

Los feeds por juego usan `highlights_only` para dar paso a lanzamientos, expansiones, temporadas, actualizaciones grandes, tráilers y oportunidades como fines de semana gratis. Los parches rutinarios, las notas de mantenimiento y los resúmenes comunitarios se omiten. Añadir un juego o canal inicia su seguimiento en silencio.

El campo **Publicación** muestra la hora local de cada lector en Discord y cuánto tiempo ha transcurrido desde la fecha que indica el feed. La clasificación usa señales editoriales y palabras clave.

**Novedades y tendencias de Steam.** El radar consulta los primeros 15 juegos de Novedades populares de Steam para Windows en España, ordenados por fecha de lanzamiento. La primera consulta guarda los juegos en silencio. Después envía un aviso de prioridad alta cuando detecta un juego que no aparecía en el historial activo. La alerta muestra cuándo lo detectó el radar y enlaza a la ficha de Steam. Un juego que lleva más de 30 días fuera del historial puede volver a generar un aviso.

El radar da preferencia a la fuente oficial cuando detecta coincidencias en la misma consulta. Compara URLs sin parámetros de seguimiento y compara titulares parecidos en una ventana de 72 horas. Titulares muy diferentes sobre el mismo hecho pueden pasar y titulares casi idénticos pueden agruparse. El envío habitual solo publica avisos de prioridad alta. La simulación y la muestra también admiten prioridad media. Se omiten las entradas fechadas hace más de 48 horas. Las entradas sin fecha pueden generar alertas tras el arranque silencioso. Se procesan hasta 15 alertas por ejecución, con una pausa entre envíos y reintentos acotados para HTTP 429.

## Ejecución y mantenimiento

Con Python 3.11 o superior, sin dependencias externas:

```sh
python -m unittest discover -v
python radar.py --dry-run
```

GitHub Actions programa consultas cada cinco minutos en un ejecutor estándar de Ubuntu. GitHub puede retrasar u omitir ejecuciones por carga y desactivar el horario después de 60 días sin actividad en el repositorio. El coste previsto es **0 €/mes** con el repositorio público y el ejecutor estándar. El radar funciona con el ordenador apagado y sin ChatGPT Plus. [Horario de Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) · [Facturación de Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions)

La rama pública `radar-state` conserva URLs públicas, datos para comparar titulares y validadores HTTP, sin webhooks ni credenciales. La ventana activa de historial es de 30 días. El flujo serializa las ejecuciones. Un error aislado de un feed permite continuar con los demás. Si Discord rechaza un aviso, se puede reintentar mientras la publicación siga disponible en el feed. Si Discord acepta el mensaje y el ejecutor se interrumpe antes de guardar el estado en GitHub, podría repetirse.
