# Adelanto de Facturas – Banco de Cuylandia

Documento de producto · Versión 1.1 · Diciembre 2026
Contenido 100 % ficticio, creado para el Proyecto Integrador del programa Data Scientist Cognitive. Banco de Cuylandia, sus productos, condiciones y empresas mencionadas no existen.

## Qué es el Adelanto de Facturas (factoring electrónico)

El Adelanto de Facturas es el producto de factoring electrónico de Banco de Cuylandia para pequeños negocios. Permite que una empresa reciba hoy el dinero de las facturas negociables que emitió a sus clientes, en lugar de esperar a que venzan.

La empresa cede al banco el derecho de cobro de la factura. El banco le adelanta un porcentaje del monto y, al vencimiento, cobra la factura directamente a la empresa que debe pagarla.

Es una forma de obtener liquidez a partir de ventas ya realizadas, sin esperar 30, 60 o 90 días para cobrar.

## Participantes de la operación

- **Girador (cliente o proveedor):** la empresa que vendió bienes o prestó servicios, emitió la factura y solicita el adelanto.
- **Aceptante (pagador o deudor):** la empresa a la que se le emitió la factura y que está obligada a pagarla en la fecha de vencimiento. Es quien da la conformidad de la factura.
- **Banco de Cuylandia (factor):** adquiere el derecho de cobro, adelanta el dinero al girador y cobra la factura al aceptante al vencimiento.

Importante: lo que se evalúa principalmente es al **aceptante**, porque es quien pagará la factura. Solo se pueden adelantar facturas emitidas a aceptantes con buena calificación crediticia según la evaluación del banco. Sin un aceptante calificado no hay factura financiable.

## Línea de factoring

El producto opera sobre una **línea revolvente** asignada al girador: a medida que los aceptantes pagan las facturas, la línea se libera y se puede volver a usar.

| Segmento | Ventas anuales | Línea mínima | Línea máxima |
| --- | --- | --- | --- |
| PYME | Menos de S/ 6 millones | S/ 30,000 | S/ 1,500,000 |
| Banca Negocios | De S/ 6 a S/ 75 millones | S/ 30,000 | S/ 15,000,000 |

Los negocios contactados en la campaña tienen una línea preaprobada. El total adelantado en un momento dado no puede superar la línea disponible.

## Modalidad: sin recurso para aceptantes calificados

El Adelanto de Facturas de Banco de Cuylandia es **sin recurso** cuando la factura está emitida a un aceptante calificado por el banco.

- **Sin recurso:** si el aceptante no paga por insolvencia, el banco asume esa pérdida y no se la cobra al girador.
- **Con recurso (referencia):** en otras modalidades del mercado, si el aceptante no paga, el girador debe devolver el dinero adelantado. Banco de Cuylandia no ofrece esta modalidad en la campaña.

Precisión clave: "sin recurso" no cubre cualquier problema. Si la factura tiene una disputa comercial (mercadería defectuosa, servicio no prestado), una nota de crédito posterior, si fue cedida dos veces o si ya había sido pagada, el banco puede reclamar al girador la devolución del adelanto.

## Condiciones del producto

| Condición | Valor (ficticio) |
| --- | --- |
| Porcentaje de adelanto | Hasta 95 % del valor neto de la factura |
| Moneda | Soles (S/) |
| Monto mínimo por factura | S/ 2,000 |
| Plazo de la factura al momento del adelanto | Entre 15 y 180 días hasta el vencimiento (algunos aceptantes tienen un plazo máximo menor) |
| Tasa referencial | TEA de 14.5 % a 22.8 %, según la evaluación del cliente y el plazo |
| Tasa en la campaña | Cada negocio de la campaña tiene una TEA preaprobada dentro de ese rango |
| Comisión | 0.35 % flat sobre el monto desembolsado |
| Tiempo de desembolso | Hasta 24 horas hábiles después de la conformidad del aceptante |
| Garantías | No se solicitan garantías adicionales para facturas de aceptantes calificados |

El 5 % no adelantado no se pierde: se abona al girador cuando el aceptante paga la factura completa al vencimiento.

## Cómo se calcula el adelanto

El interés y la comisión se descuentan al momento del desembolso. El interés se calcula sobre el monto adelantado, por los días que faltan para el vencimiento, usando la TEA del cliente:

- Monto adelantado = valor neto de la factura × 95 %
- Interés = monto adelantado × ((1 + TEA) ^ (días / 360) − 1)
- Comisión = monto adelantado × 0.35 %
- Abono neto al girador = monto adelantado − interés − comisión
- Saldo pendiente = valor neto de la factura − monto adelantado (se abona al vencimiento)

## Ejemplo numérico de un adelanto

Un negocio tiene una factura de S/ 50,000 emitida a un aceptante calificado, con vencimiento en 60 días. Su TEA preaprobada es 16.9 %.

| Concepto | Cálculo | Resultado |
| --- | --- | --- |
| Monto adelantado | S/ 50,000 × 95 % | S/ 47,500.00 |
| Interés | S/ 47,500 × ((1.169) ^ (60/360) − 1) | S/ 1,252.40 |
| Comisión | S/ 47,500 × 0.35 % | S/ 166.25 |
| Abono neto al girador | S/ 47,500 − S/ 1,252.40 − S/ 166.25 | S/ 46,081.35 |
| Saldo pendiente al vencimiento | S/ 50,000 − S/ 47,500 | S/ 2,500.00 |

Este ejemplo es referencial. El monto final lo confirma el asesor después de revisar las facturas reales y la conformidad del aceptante.

## Requisitos para operar

1. Ser una empresa con RUC activo y estar al día en sus obligaciones con Banco de Cuylandia.
2. Haber emitido facturas a crédito a sus clientes en los últimos 12 meses.
3. Tener facturas negociables emitidas a aceptantes calificados por el banco.
4. Que la factura no esté vencida, no tenga disputas comerciales y no haya sido cedida a otra entidad.
5. Tener línea de factoring disponible.
6. Tener una cuenta empresarial en Banco de Cuylandia para recibir el desembolso (si no la tiene, el asesor la abre en la misma cita).
7. Firmar el contrato marco de Adelanto de Facturas (una sola vez).

## Proceso paso a paso

1. **Cita con el asesor:** revisa las facturas, los aceptantes y confirma las condiciones.
2. **Firma del contrato marco:** se firma digitalmente una sola vez; luego cada adelanto se solicita sin nuevos contratos.
3. **Carga de facturas:** el girador selecciona las facturas en la Banca por Internet Empresas de Cuylandia.
4. **Conformidad del aceptante:** el aceptante confirma que la factura es correcta y que la pagará al vencimiento.
5. **Desembolso:** el banco abona el monto neto en la cuenta del girador en hasta 24 horas hábiles.
6. **Cobro al vencimiento:** el aceptante paga la factura al banco y el banco abona al girador el saldo pendiente. La línea se libera.

## Beneficios para el negocio

- Convierte ventas al crédito en efectivo inmediato para pagar proveedores, planillas o comprar mercadería.
- No requiere garantías adicionales para aceptantes calificados.
- En la modalidad sin recurso, el riesgo de insolvencia del aceptante lo asume el banco.
- La línea es revolvente: se libera a medida que los aceptantes pagan.
- Se pueden adelantar solo las facturas que el negocio elija, cuando lo necesite.
- Todo el proceso posterior a la firma es digital.

## Adelanto de facturas frente a confirming

- **Adelanto de facturas (factoring):** lo solicita el proveedor (girador), que tiene facturas por cobrar y quiere adelantar ese cobro.
- **Confirming:** lo contrata la empresa compradora para gestionar el pago a sus proveedores, quienes pueden adelantar el cobro.

Este documento y la campaña se refieren solo al Adelanto de Facturas.
