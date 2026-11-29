<!-- Título: `tipo(ámbito): resumen en inglés (TWO-n)`. Sin identificador solo si es trivial. -->
<!-- Los checks `flujo` y `gate` exigen contenido propio en estas secciones: los comentarios no cuentan. -->
<!-- Con identificador, «Tamaño» siempre y «Revisión» si no es trivial. En rutas delicadas, además «Evidencia» y «Peligro de fusión», y el tamaño no puede ser trivial ni normal. -->

## Tamaño

<!-- Trivial, normal o complejo, más las marcas «delicado» y «control» si las tiene, y su motivo. En zona delicada, `complejo` o `delicado` primero. El check `gate` recalcula el tamaño y las marcas sobre el diff y falla si superan lo declarado. -->

## Qué cambia

<!-- Si pasa de unas 600 líneas sin contar lockfiles, por qué no se partió. -->

## Decisiones

<!-- Lo reversible que decidiste sin preguntar (ADR 0020, «decide y deja constancia»): enfoque, nombres, estructura, empujar la rama, abrir el PR, activar Auto-fix. Cada decisión con su porqué en una línea. Lo irreversible, lo que cuesta dinero, producción y los controles no se deciden aquí: van a la persona. -->

## Tests existentes cambiados

<!-- Solo si modifica o borra tests o snapshots existentes, o añade un skip o un `only`: la ruta de cada fichero y por qué cambia el comportamiento. Si no, borra la sección. -->

## Dependencias nuevas

<!-- Solo si el lockfile trae paquetes nuevos: el nombre de cada uno y para qué. Si no, borra la sección. -->

## Evidencia

<!-- `just check` completo en local, la salida del test en rojo y lo que se probó a mano. -->

## Revisión

<!-- Cuántos subagentes revisaron y qué encontraron: lo arreglado y lo que queda abierto. -->

## Antes y después

## No comprobado

## Peligro de fusión

<!-- Puerta de un sentido o de dos, y cómo se deshace. -->
