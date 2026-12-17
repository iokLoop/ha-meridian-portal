# Meridian Portal — diseño (integración de datos)

Fecha: 2026-12-17 · Estado: **aprobado** (2026-12-17)

## Por qué
El usuario quiere su consumo eléctrico de la cooperativa (Owen Electric) en Home Assistant para, después, compararlo con la temperatura real y con lo que miden sus enchufes (reparto del consumo y coste por equipo). Eso son **dos piezas**:

1. **Esta integración (pública):** solo trae los datos del portal de clientes de **Meridian Cooperative** (antes SEDC), que usan muchas cooperativas de EE. UU. Se publica en GitHub e instala por HACS.
2. **El análisis (privado, otra pieza):** temperatura, reparto, coste por equipo y avisos. Se diseña aparte (probablemente paquetes de `casa-como-codigo`).

## Objetivos
- Consumo eléctrico **por hora** y **diario** en el panel de Energía, con historial (backfill).
- **Lectura del medidor**, **clima de la cooperativa** (temperatura máx/mín/media, grados-día) y, si el portal lo permite, **facturas** (importe, kWh, período) como datos en HA.
- Funcionar con cualquier cooperativa de Meridian; probadas/conocidas: **Owen Electric** (KY) y **York Electric** (SC).
- Reconocimiento explícito al trabajo original (ver *Créditos*).

## No objetivos
- Nada de análisis, reparto, coste por equipo ni avisos (eso es la pieza 2).
- No es tiempo real: el portal publica con ~1 día de retraso.
- Gas (YCNGA) no entra en v1; queda como ampliación (el original ya lo soporta).

## Anti-objetivos (fracaso aunque funcione)
- Que el repo público contenga datos reales de una cuenta (respuestas, números, nombres). Pruebas solo con datos inventados.
- Bombardear el portal: provocar el captcha, bloquear la cuenta o parecer un ataque. Sin reintentos en bucle; peticiones espaciadas.
- Chocar con la integración original si alguien tiene las dos instaladas.

## Restricciones y hechos comprobados (2026-12-17, portal de Owen)
- Portal DNN en `https://<host>/onlineportal/`. Login por formulario (`txtUsername`, `txtPassword`, `*_btnLogin`) con estado oculto ASP.NET. Hay **MFA** (desactivado hoy en sesión anónima) y **captcha** condicional.
- Tras el login, `My-Account/Usage-History` contiene campos ocultos `*_hdnkeymbr` (8 dígitos, con ceros) y `*_hdnmbrsep` (`NNNNNN-NNN`).
- Diario: `POST DesktopModules/MeterUsage/API/MeterData.aspx/GetDailyUsageData` con `keymbr`, `MemberSep`, `StartDate`, `EndDate` (MM/DD/YYYY), `IsEnergy`, `IsPPM`, `IsCostEnable`. Con `keymbr` sin ceros responde **500** (el original lo manda sin ceros: funciona en York, no en Owen).
  - Campos con datos: `TOTALENERGY`, `USEDFROMGRID`, `ENDREADING`, `AVG_TEMP`, `MAX_TEMP`, `MIN_TEMP`, `H_DEGREE_DAY`, `C_DEGREE_DAY`, `AVERAGEUSAGE`, `DAILYTIMESTAMP`. Vacíos en Owen: coste, picos de kW, generación.
  - kWh diarios llegan **enteros**.
- Por hora: `POST .../MeterData.aspx/GetIntervalData` con `keymbr`, `MemberSep`, `StartDate`, `EndDate`, `IntervalType` (`"60"` por defecto; el portal ofrece 5/15/30/60). 24 filas/día con `KWH` (3 decimales), `UsageHourDate`, `Temp`, `Humidity`, `WindSpeed`. Voltaje, factor de potencia y cortes vienen vacíos (`NaN`).
- Mensual y facturas: el portal y la app los muestran; **endpoint aún sin probar**.
- Zona horaria del medidor: America/New_York (Owen y York). Debe ser configurable por si otra cooperativa está en otra zona.
- El IPS del UDM del usuario castiga ráfagas: en sus pruebas, una sesión y peticiones espaciadas.

## Enfoques considerados
| Enfoque | Qué es | Pros | Contras |
|---|---|---|---|
| 1. Usar la original + Owen | Añadir Owen y el arreglo de `keymbr` a `ajmeese7/ha-meridian-utility-usage` | Mínimo trabajo | Solo kWh diario; estructura fija a 2 proveedores |
| 2a. Copia ligera | Fork con Owen + datos por hora | Poco código | Sigue limitada a consumo |
| **2b. Integración propia completa** ✅ | Nueva, genérica para Meridian, reutilizando lo aprendido del original | Por hora + medidor + clima + facturas; cualquier cooperativa; publicable | Más trabajo y mantenimiento propio |

**Elegido: 2b** (el usuario: "a tope"), generalizada a Meridian y publicable.

## Diseño
**Idioma:** todo lo de la integración en **inglés**: código, comentarios, textos de la interfaz (`strings.json`/`translations/en.json`), mensajes de log, README y CHANGELOG. Este documento de diseño queda en español (es interno).

**Nombre:** repo `ha-meridian-portal`, dominio `meridian_portal` (distinto de `meridian_usage` del original, para que puedan convivir). *(propuesta)*

**Configuración (config flow):**
1. Elegir cooperativa de una lista conocida (Owen Electric, York Electric) **o** escribir la dirección del portal (`https://…`; se valida que tenga `/onlineportal/Customer-Login`).
2. Usuario y contraseña del portal. Se prueba el login y una lectura antes de guardar.
   - El usuario se envía **tal cual** lo escribe la persona: número de cuenta con guion (`NNNNNN-NNN`), sin guion (`NNNNNNNNN`) o correo, según la cooperativa. Owen acepta el número sin guion (comprobado).
   - Si el login falla y el usuario parece un número de cuenta, el error sugiere el **otro formato** (con/sin guion). **Nunca** se prueba automáticamente: cada intento fallido acerca el captcha o el bloqueo.
   - No confundir con `keymbr` (número con ceros que pide la API de datos): ese se lee del campo oculto de la página tras el login, no del usuario.
3. Opciones: zona horaria del medidor (por defecto America/New_York), días de historial por hora a traer al instalar.
- Reautenticación cuando el portal rechaza la sesión o pide MFA/captcha (estado "requiere atención", sin reintentar).

**Cliente del portal:** basado en el del original (login por formulario, solo redirecciones al mismo origen, sin registrar credenciales). Cambios:
- `keymbr` y `mbrsep` se leen de los **campos ocultos** de Usage-History (sirve para Owen y York sin casos especiales); `#idviewall` como respaldo.
- Métodos: `daily(start, end)`, `interval(start, end, minutes=60)`, `bills()` (si existe).
- Peticiones espaciadas (≥2 s) y un tope por actualización.

**Datos en HA:**
- **Estadísticas externas** (para Energía y gráficos históricos):
  - `meridian_portal:<id>_energy` — kWh **por hora**, acumulado (`has_sum`), timestamps reales de la hora. Si un día no tiene datos por hora, se deja el hueco y se registra en el log; el diario **no** se reparte en horas inventadas *(propuesta)*.
  - `meridian_portal:<id>_temperature` — temperatura por hora de la cooperativa (media).
- **Sensores** (entidades normales, para tarjetas, automatizaciones y la pieza 2):
  - Consumo de ayer (kWh), lectura del medidor (kWh, `total_increasing`), temperatura media/máx/mín de ayer, grados-día de calor/frío de ayer, consumo medio de referencia.
  - Si hay facturas: importe de la última factura, kWh facturados, fechas del período, próxima lectura.
- `<id>` = identificador estable de la cuenta sin exponer el número (p. ej. hash corto) *(propuesta)*.

**Actualización:** cada 6 h por defecto (el portal publica una vez al día). Al instalar: diario de 90 días + por hora de N días (por defecto 30), en tandas espaciadas. Después solo los días que faltan o han cambiado.

**Calidad para publicarla:**
- Pruebas con respuestas **sintéticas** (nunca reales).
- Validación HACS + hassfest en CI.
- README en inglés con: cooperativas probadas (Owen, York), cómo saber si tu cooperativa usa Meridian (`/onlineportal/` y copyright "Meridian Cooperative"), límites (retraso, MFA/captcha), privacidad y aviso de que no es oficial ni está afiliada a Meridian ni a las cooperativas.

## Créditos (obligatorio)
- Basada en **[ajmeese7/ha-meridian-utility-usage](https://github.com/ajmeese7/ha-meridian-utility-usage)** (Apache-2.0): flujo de login, manejo de redirecciones e historial.
- Cumplir Apache-2.0: conservar la licencia y avisos de copyright del original en los archivos derivados, indicar en cada archivo modificado que fue cambiado, y sección **Credits** en el README con enlace al autor.
- Ofrecer al autor original el arreglo de `keymbr` (issue o PR) aunque esta integración sea aparte.

## Dónde vive
- Desarrollo en `proyectos_ha/meridian-portal/` (repo git propio; `proyectos_ha` lo trata como dependencia, igual que netwarden).
- Publicación en GitHub: **cuenta y momento los decide el usuario** (paso aparte, con su confirmación).

## Queda al constructor
- Estructura interna del código, nombres de clases, formato exacto de las pruebas.
- Descubrir el endpoint de facturas/mensual (una sesión, espaciada) y decidir si entra en v1 o en una 0.2.
- Comprobar si `GetIntervalData` acepta rangos de varios días (menos peticiones).
