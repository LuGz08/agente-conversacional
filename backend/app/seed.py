"""

Este script se encarga de poblar la base de datos con datos iniciales para pruebas y desarrollo. 
Crea zonas, habilidades, servicios, técnicos, clientes, visitas y eventos de agenda. 
Antes de insertar los datos, limpia las tablas para evitar duplicados.
 Se puede ejecutar directamente para restablecer el estado de la base de datos.

"""
from datetime import datetime, time

from app.core.database import SessionLocal, Base, engine
from app.core.models import (
    Zone,
    Client,
    Skill,
    Service,
    ServiceSkill,
    Technician,
    TechnicianSkill,
    Visit,
    AgendaEvent,
    TipoProducto,
    Marca,
    Modelo,
    Producto,
    ClienteProducto,
)

Base.metadata.create_all(bind=engine)


def seed():

    db = SessionLocal()

    try:

        # limpiar tablas
        db.query(ClienteProducto).delete()
        db.query(Producto).delete()
        db.query(Modelo).delete()
        db.query(Marca).delete()
        db.query(TipoProducto).delete()
        db.query(AgendaEvent).delete()
        db.query(Visit).delete()
        db.query(TechnicianSkill).delete()
        db.query(ServiceSkill).delete()
        db.query(Technician).delete()
        db.query(Service).delete()
        db.query(Skill).delete()
        db.query(Client).delete()
        db.query(Zone).delete()

        db.commit()

        print("Base limpiada")

        # =========================
        # ZONAS
        # =========================

        villarrica = Zone(name="Villarrica")
        pucon = Zone(name="Pucón")

        db.add_all([villarrica, pucon])
        db.commit()

        db.refresh(villarrica)
        db.refresh(pucon)

        print("Zonas creadas")

        # =========================
        # SKILLS
        # =========================

        skill_lavadora = Skill(name="lavadora")
        skill_refrigeracion = Skill(name="refrigeracion")
        skill_diagnostico = Skill(name="diagnostico")

        db.add_all([
            skill_lavadora,
            skill_refrigeracion,
            skill_diagnostico
        ])

        db.commit()

        print("Skills creadas")

        # =========================
        # SERVICIOS
        # =========================

        servicio_lavadora = Service(
            name="Reparación de lavadora",
            duration_minutes=60,
            description="Reparación de lavadoras domésticas",
        )

        servicio_refrigerador = Service(
            name="Reparación de refrigerador",
            duration_minutes=90,
            description="Reparación de refrigeradores",
        )

        db.add_all([
            servicio_lavadora,
            servicio_refrigerador
        ])

        db.commit()

        db.refresh(servicio_lavadora)
        db.refresh(servicio_refrigerador)

        print("Servicios creados")

        # =========================
        # SERVICIO -> SKILLS
        # =========================

        ss1 = ServiceSkill(
            service_id=servicio_lavadora.id,
            skill_id=skill_lavadora.id
        )

        ss2 = ServiceSkill(
            service_id=servicio_refrigerador.id,
            skill_id=skill_refrigeracion.id
        )

        db.add_all([ss1, ss2])
        db.commit()

        print("Relación servicio-skill creada")

        # =========================
        # TECNICOS
        # =========================

        tech_1 = Technician(
            name="Ricardo Molina",
            zone_id=villarrica.id,
            phone="56911111111",
            work_start=time(9, 0),
            work_end=time(18, 0),
            max_daily_visits=4,
            active=True
        )

        tech_2 = Technician(
            name="Camila Reyes",
            zone_id=villarrica.id,
            phone="56922222222",
            work_start=time(10, 0),
            work_end=time(17, 30),
            max_daily_visits=4,
            active=True
        )

        tech_3 = Technician(
            name="Tomás Silva",
            zone_id=pucon.id,
            phone="56933333333",
            work_start=time(9, 0),
            work_end=time(18, 0),
            max_daily_visits=4,
            active=True
        )

        tech_4 = Technician(
            name="Andrés González",
            zone_id=pucon.id,
            phone="56944433322",
            work_start=time(9, 0),
            work_end=time(18, 0),
            max_daily_visits=4,
            active=True
        )

        tech_5 = Technician(
            name="Luis Campos",
            zone_id=villarrica.id,
            phone="56955544433",
            work_start=time(9, 0),
            work_end=time(17, 30),
            max_daily_visits=4,
            active=True
        )

        db.add_all([tech_1, tech_2, tech_3, tech_4, tech_5])
        db.commit()

        db.refresh(tech_1)
        db.refresh(tech_2)
        db.refresh(tech_3)
        db.refresh(tech_4)
        db.refresh(tech_5)

        print("Técnicos creados")

        # =========================
        # TECNICO -> SKILLS
        # =========================

        ts1 = TechnicianSkill(
            technician_id=tech_1.id,
            skill_id=skill_lavadora.id
        )

        ts1b = TechnicianSkill(
            technician_id=tech_1.id,
            skill_id=skill_refrigeracion.id
        )

        ts2 = TechnicianSkill(
            technician_id=tech_2.id,
            skill_id=skill_lavadora.id
        )

        ts2b = TechnicianSkill(
            technician_id=tech_2.id,
            skill_id=skill_refrigeracion.id
        )

        ts3 = TechnicianSkill(
            technician_id=tech_3.id,
            skill_id=skill_refrigeracion.id
        )

        # tech_4 (Andrés): solo lavadora  — complementa a Tomás en Pucón
        ts4 = TechnicianSkill(
            technician_id=tech_4.id,
            skill_id=skill_lavadora.id
        )

        # tech_5 (Luis): lavadora + refrigeracion  — refuerzo en Villarrica
        ts5a = TechnicianSkill(
            technician_id=tech_5.id,
            skill_id=skill_lavadora.id
        )
        ts5b = TechnicianSkill(
            technician_id=tech_5.id,
            skill_id=skill_refrigeracion.id
        )

        db.add_all([ts1, ts1b, ts2, ts2b, ts3, ts4, ts5a, ts5b])
        db.commit()

        print("Relación técnico-skill creada")

        # =========================
        # CLIENTES
        # =========================

        cliente = Client(
            rut="12345678-9",
            name="Josue Morales",
            contact="56999999999",
            address="Av Siempre Viva 123",
            zone_id=villarrica.id
        )

        cliente2 = Client(
            rut="98765432-1",
            name="María González",
            contact="56988888888",
            address="Calle Los Robles 456",
            zone_id=villarrica.id
        )

        cliente3 = Client(
            rut="11222333-4",
            name="Pedro Soto",
            contact="56977777777",
            address="Pasaje El Bosque 789",
            zone_id=pucon.id
        )

        cliente4 = Client(
            rut="15432167-8",
            name="Ana Ramírez",
            contact="56966666666",
            address="Av. Las Araucarias 321",
            zone_id=villarrica.id
        )

        cliente5 = Client(
            rut="9876543-2",
            name="Carlos Fuentes",
            contact="56955555555",
            address="Calle Pucón Centro 100",
            zone_id=pucon.id
        )

        cliente6 = Client(
            rut="16789012-3",
            name="Valentina Díaz",
            contact="56944444444",
            address="Pasaje Los Pinos 55",
            zone_id=pucon.id
        )

        db.add_all([cliente, cliente2, cliente3, cliente4, cliente5, cliente6])
        db.commit()

        db.refresh(cliente)
        db.refresh(cliente2)
        db.refresh(cliente3)
        db.refresh(cliente4)
        db.refresh(cliente5)
        db.refresh(cliente6)

        print("Clientes creados")

        # =========================
        # TIPOS DE PRODUCTO
        # =========================

        tipo_lavadora = TipoProducto(nombre_tipo="Lavadora")
        tipo_refrigerador = TipoProducto(nombre_tipo="Refrigerador")
        tipo_microondas = TipoProducto(nombre_tipo="Microondas")

        db.add_all([tipo_lavadora, tipo_refrigerador, tipo_microondas])
        db.commit()
        db.refresh(tipo_lavadora)
        db.refresh(tipo_refrigerador)
        db.refresh(tipo_microondas)

        print("Tipos de producto creados")

        # =========================
        # MARCAS
        # =========================

        marca_samsung = Marca(nombre_marca="Samsung")
        marca_lg = Marca(nombre_marca="LG")
        marca_whirlpool = Marca(nombre_marca="Whirlpool")

        db.add_all([marca_samsung, marca_lg, marca_whirlpool])
        db.commit()
        db.refresh(marca_samsung)
        db.refresh(marca_lg)
        db.refresh(marca_whirlpool)

        print("Marcas creadas")

        # =========================
        # MODELOS
        # =========================

        modelo_wf1 = Modelo(
            id_marca=marca_samsung.id_marca,
            nombre_modelo="WF45R6100AW",
            sku="SAM-WF45R6100AW"
        )
        modelo_rf1 = Modelo(
            id_marca=marca_samsung.id_marca,
            nombre_modelo="RF40J9071SR",
            sku="SAM-RF40J9071SR"
        )
        modelo_lg1 = Modelo(
            id_marca=marca_lg.id_marca,
            nombre_modelo="WM3400CW",
            sku="LG-WM3400CW"
        )

        db.add_all([modelo_wf1, modelo_rf1, modelo_lg1])
        db.commit()
        db.refresh(modelo_wf1)
        db.refresh(modelo_rf1)
        db.refresh(modelo_lg1)

        print("Modelos creados")

        # =========================
        # PRODUCTOS
        # =========================

        producto_lavadora = Producto(
            id_tipo_producto=tipo_lavadora.id_tipo_producto,
            id_marca=marca_samsung.id_marca,
            id_modelo=modelo_wf1.id_modelo,
            descripcion="Lavadora Samsung WF45R6100AW frontal 4.5 cu.ft.",
            caracteristicas_principales="Carga frontal, 4.5 cu.ft., 1200 RPM, WiFi integrado"
        )
        producto_refrigerador = Producto(
            id_tipo_producto=tipo_refrigerador.id_tipo_producto,
            id_marca=marca_samsung.id_marca,
            id_modelo=modelo_rf1.id_modelo,
            descripcion="Refrigerador Samsung RF40J9071SR French Door 400L",
            caracteristicas_principales="French Door, 400L, No Frost, dispensador de agua"
        )
        producto_lavadora_lg = Producto(
            id_tipo_producto=tipo_lavadora.id_tipo_producto,
            id_marca=marca_lg.id_marca,
            id_modelo=modelo_lg1.id_modelo,
            descripcion="Lavadora LG WM3400CW frontal 4.5 cu.ft.",
            caracteristicas_principales="Carga frontal, 4.5 cu.ft., TurboWash 360"
        )

        db.add_all([producto_lavadora, producto_refrigerador, producto_lavadora_lg])
        db.commit()
        db.refresh(producto_lavadora)
        db.refresh(producto_refrigerador)
        db.refresh(producto_lavadora_lg)

        print("Productos creados")

        # =========================
        # CLIENTE <-> PRODUCTOS
        # =========================

        # Más modelos para los nuevos clientes
        modelo_lg_ref1 = Modelo(
            id_marca=marca_lg.id_marca,
            nombre_modelo="GR-B247SLUS",
            sku="LG-GR-B247SLUS"
        )
        modelo_whirlpool_lav = Modelo(
            id_marca=marca_whirlpool.id_marca,
            nombre_modelo="WFW5000DW",
            sku="WHP-WFW5000DW"
        )
        modelo_whirlpool_ref = Modelo(
            id_marca=marca_whirlpool.id_marca,
            nombre_modelo="WRS325SDHZ",
            sku="WHP-WRS325SDHZ"
        )
        modelo_samsung_micro = Modelo(
            id_marca=marca_samsung.id_marca,
            nombre_modelo="MS23K3513AK",
            sku="SAM-MS23K3513AK"
        )

        db.add_all([modelo_lg_ref1, modelo_whirlpool_lav, modelo_whirlpool_ref, modelo_samsung_micro])
        db.commit()
        db.refresh(modelo_lg_ref1)
        db.refresh(modelo_whirlpool_lav)
        db.refresh(modelo_whirlpool_ref)
        db.refresh(modelo_samsung_micro)

        # Más productos
        producto_refrigerador_lg = Producto(
            id_tipo_producto=tipo_refrigerador.id_tipo_producto,
            id_marca=marca_lg.id_marca,
            id_modelo=modelo_lg_ref1.id_modelo,
            descripcion="Refrigerador LG GR-B247SLUS Side by Side 620L",
            caracteristicas_principales="Side by Side, 620L, No Frost, dispensador de agua e hielo"
        )
        producto_lavadora_whirlpool = Producto(
            id_tipo_producto=tipo_lavadora.id_tipo_producto,
            id_marca=marca_whirlpool.id_marca,
            id_modelo=modelo_whirlpool_lav.id_modelo,
            descripcion="Lavadora Whirlpool WFW5000DW frontal 4.3 cu.ft.",
            caracteristicas_principales="Carga frontal, 4.3 cu.ft., 1400 RPM"
        )
        producto_refrigerador_whirlpool = Producto(
            id_tipo_producto=tipo_refrigerador.id_tipo_producto,
            id_marca=marca_whirlpool.id_marca,
            id_modelo=modelo_whirlpool_ref.id_modelo,
            descripcion="Refrigerador Whirlpool WRS325SDHZ Side by Side 524L",
            caracteristicas_principales="Side by Side, 524L, No Frost"
        )
        producto_microondas_samsung = Producto(
            id_tipo_producto=tipo_microondas.id_tipo_producto,
            id_marca=marca_samsung.id_marca,
            id_modelo=modelo_samsung_micro.id_modelo,
            descripcion="Microondas Samsung MS23K3513AK 23L",
            caracteristicas_principales="23 litros, 800W, negro"
        )

        db.add_all([
            producto_refrigerador_lg,
            producto_lavadora_whirlpool,
            producto_refrigerador_whirlpool,
            producto_microondas_samsung,
        ])
        db.commit()
        db.refresh(producto_refrigerador_lg)
        db.refresh(producto_lavadora_whirlpool)
        db.refresh(producto_refrigerador_whirlpool)
        db.refresh(producto_microondas_samsung)

        print("Productos adicionales creados")

        cp1 = ClienteProducto(client_id=cliente.id, id_producto=producto_lavadora.id_producto)
        cp2 = ClienteProducto(client_id=cliente.id, id_producto=producto_refrigerador.id_producto)

        # cliente2: lavadora LG + refrigerador Samsung
        cp3 = ClienteProducto(client_id=cliente2.id, id_producto=producto_lavadora_lg.id_producto)
        cp4 = ClienteProducto(client_id=cliente2.id, id_producto=producto_refrigerador.id_producto)

        # cliente3: refrigerador LG
        cp5 = ClienteProducto(client_id=cliente3.id, id_producto=producto_refrigerador_lg.id_producto)

        # cliente4: lavadora Whirlpool + microondas Samsung
        cp6 = ClienteProducto(client_id=cliente4.id, id_producto=producto_lavadora_whirlpool.id_producto)
        cp7 = ClienteProducto(client_id=cliente4.id, id_producto=producto_microondas_samsung.id_producto)

        # cliente5: refrigerador Whirlpool + lavadora Samsung
        cp8 = ClienteProducto(client_id=cliente5.id, id_producto=producto_refrigerador_whirlpool.id_producto)
        cp9 = ClienteProducto(client_id=cliente5.id, id_producto=producto_lavadora.id_producto)

        # cliente6: lavadora LG + refrigerador LG
        cp10 = ClienteProducto(client_id=cliente6.id, id_producto=producto_lavadora_lg.id_producto)
        cp11 = ClienteProducto(client_id=cliente6.id, id_producto=producto_refrigerador_lg.id_producto)

        db.add_all([cp1, cp2, cp3, cp4, cp5, cp6, cp7, cp8, cp9, cp10, cp11])
        db.commit()

        print("Relación cliente-producto creada")

        # =================================================================
        # VISITAS Y EVENTOS DE AGENDA — SEMANA ACTUAL Y SIGUIENTE
        # Hoy: miércoles 1 de abril de 2026
        # Semana actual : lun 30-mar / vie 3-abr   (Mar 30 – Apr 3)
        # Semana siguiente: lun 6-abr / vie 10-abr (Apr 6 – Apr 10)
        # =================================================================

        from datetime import timedelta

        LV = servicio_lavadora.id       # 60 min
        RF = servicio_refrigerador.id   # 90 min
        t1, t2, t3, t4, t5 = tech_1.id, tech_2.id, tech_3.id, tech_4.id, tech_5.id
        c1, c2, c4 = cliente.id, cliente2.id, cliente4.id   # Villarrica
        c3, c5, c6 = cliente3.id, cliente5.id, cliente6.id  # Pucón

        def D(month, day, hour, minute=0):
            return datetime(2026, month, day, hour, minute)

        def add_visit(client_id, tech_id, svc_id, start_dt, status="scheduled"):
            dur = 60 if svc_id == LV else 90
            end_dt = start_dt + timedelta(minutes=dur)
            v = Visit(
                client_id=client_id,
                technician_id=tech_id,
                service_id=svc_id,
                starts_at=start_dt,
                ends_at=end_dt,
                status=status,
            )
            db.add(v)
            db.flush()
            ae = AgendaEvent(
                technician_id=tech_id,
                visit_id=v.id,
                starts_at=start_dt,
                ends_at=end_dt,
                event_type="visit",
            )
            db.add(ae)

        # ------------------------------------------------------------------
        # LUNES 30 MAR  (completadas)
        # ------------------------------------------------------------------
        # Ricardo (t1) — Villarrica
        add_visit(c1, t1, LV, D(3,30, 9, 0),  "completed")
        add_visit(c2, t1, RF, D(3,30,11, 0),  "completed")
        add_visit(c4, t1, LV, D(3,30,14, 0),  "completed")
        add_visit(c1, t1, RF, D(3,30,15,30),  "completed")
        # Camila (t2) — Villarrica
        add_visit(c2, t2, RF, D(3,30,10, 0),  "completed")
        add_visit(c4, t2, LV, D(3,30,12, 0),  "completed")
        add_visit(c1, t2, LV, D(3,30,15, 0),  "completed")
        # Tomás (t3) — Pucón — sólo RF
        add_visit(c3, t3, RF, D(3,30, 9, 0),  "completed")
        add_visit(c5, t3, RF, D(3,30,11,30),  "completed")
        add_visit(c6, t3, RF, D(3,30,14, 0),  "completed")
        # Andrés (t4) — Pucón — sólo LV
        add_visit(c5, t4, LV, D(3,30, 9, 0),  "completed")
        add_visit(c6, t4, LV, D(3,30,11, 0),  "completed")
        add_visit(c3, t4, LV, D(3,30,13, 0),  "completed")
        add_visit(c5, t4, LV, D(3,30,15,30),  "completed")
        # Luis (t5) — Villarrica
        add_visit(c2, t5, LV, D(3,30, 9, 0),  "completed")
        add_visit(c4, t5, RF, D(3,30,13, 0),  "completed")

        # ------------------------------------------------------------------
        # MARTES 31 MAR  (completadas)
        # ------------------------------------------------------------------
        add_visit(c4, t1, RF, D(3,31, 9, 0),  "completed")
        add_visit(c2, t1, LV, D(3,31,11,30),  "completed")
        add_visit(c1, t1, RF, D(3,31,14, 0),  "completed")
        add_visit(c4, t1, LV, D(3,31,16,30),  "completed")

        add_visit(c1, t2, LV, D(3,31,10, 0),  "completed")
        add_visit(c4, t2, RF, D(3,31,12, 0),  "completed")
        add_visit(c2, t2, LV, D(3,31,15, 0),  "completed")

        add_visit(c5, t3, RF, D(3,31, 9, 0),  "completed")
        add_visit(c3, t3, RF, D(3,31,11,30),  "completed")
        add_visit(c6, t3, RF, D(3,31,14, 0),  "completed")
        add_visit(c5, t3, RF, D(3,31,16,30),  "completed")

        add_visit(c6, t4, LV, D(3,31, 9, 0),  "completed")
        add_visit(c3, t4, LV, D(3,31,11, 0),  "completed")
        add_visit(c5, t4, LV, D(3,31,13, 0),  "completed")
        add_visit(c6, t4, LV, D(3,31,15, 0),  "completed")

        add_visit(c1, t5, RF, D(3,31,10, 0),  "completed")
        add_visit(c4, t5, LV, D(3,31,13, 0),  "completed")

        # ------------------------------------------------------------------
        # MIÉRCOLES 1 ABR  (completadas — hoy ya terminado)
        # ------------------------------------------------------------------
        add_visit(c2, t1, LV, D(4, 1, 9, 0),  "completed")
        add_visit(c4, t1, RF, D(4, 1,11, 0),  "completed")
        add_visit(c1, t1, LV, D(4, 1,14,30),  "completed")

        add_visit(c2, t2, RF, D(4, 1,10, 0),  "completed")
        add_visit(c4, t2, LV, D(4, 1,13, 0),  "completed")
        add_visit(c1, t2, RF, D(4, 1,15,30),  "completed")

        add_visit(c3, t3, RF, D(4, 1, 9, 0),  "completed")
        add_visit(c5, t3, RF, D(4, 1,12, 0),  "completed")

        add_visit(c5, t4, LV, D(4, 1, 9, 0),  "completed")
        add_visit(c6, t4, LV, D(4, 1,11, 0),  "completed")
        add_visit(c3, t4, LV, D(4, 1,14, 0),  "completed")

        add_visit(c4, t5, LV, D(4, 1,11, 0),  "completed")

        # ------------------------------------------------------------------
        # JUEVES 2 ABR  (agendadas — 2 visitas por técnico, dejan ventanas)
        # ------------------------------------------------------------------
        add_visit(c1, t1, LV, D(4, 2, 9, 0))
        add_visit(c2, t1, RF, D(4, 2,11,30))

        add_visit(c4, t2, RF, D(4, 2,10,30))
        add_visit(c1, t2, LV, D(4, 2,14, 0))

        add_visit(c6, t3, RF, D(4, 2, 9, 0))
        add_visit(c3, t3, RF, D(4, 2,13, 0))

        add_visit(c3, t4, LV, D(4, 2,10, 0))
        add_visit(c5, t4, LV, D(4, 2,14, 0))

        add_visit(c2, t5, RF, D(4, 2, 9, 0))

        # ------------------------------------------------------------------
        # VIERNES 3 ABR  (agendadas — días apretados)
        # ------------------------------------------------------------------
        add_visit(c4, t1, LV, D(4, 3, 9, 0))
        add_visit(c2, t1, RF, D(4, 3,10,30))
        add_visit(c1, t1, LV, D(4, 3,13,30))
        add_visit(c4, t1, RF, D(4, 3,15,30))

        add_visit(c2, t2, LV, D(4, 3,10, 0))
        add_visit(c1, t2, RF, D(4, 3,12,30))
        add_visit(c4, t2, LV, D(4, 3,15,30))

        add_visit(c5, t3, RF, D(4, 3, 9, 0))
        add_visit(c6, t3, RF, D(4, 3,12, 0))
        add_visit(c3, t3, RF, D(4, 3,15,30))

        add_visit(c6, t4, LV, D(4, 3, 9, 0))
        add_visit(c3, t4, LV, D(4, 3,11, 0))
        add_visit(c5, t4, LV, D(4, 3,13,30))
        add_visit(c6, t4, LV, D(4, 3,15,30))

        add_visit(c1, t5, LV, D(4, 3,10, 0))
        add_visit(c4, t5, RF, D(4, 3,14, 0))

        db.commit()
        print("Visitas semana actual creadas")

        # ------------------------------------------------------------------
        # LUNES 6 ABR  (agendadas — 3 visitas por técnico)
        # ------------------------------------------------------------------
        add_visit(c2, t1, RF, D(4, 6, 9, 0))
        add_visit(c4, t1, LV, D(4, 6,12, 0))
        add_visit(c1, t1, RF, D(4, 6,15, 0))

        add_visit(c4, t2, LV, D(4, 6,10, 0))
        add_visit(c2, t2, RF, D(4, 6,12, 0))
        add_visit(c1, t2, LV, D(4, 6,15,30))

        add_visit(c3, t3, RF, D(4, 6, 9, 0))
        add_visit(c5, t3, RF, D(4, 6,12, 0))
        add_visit(c6, t3, RF, D(4, 6,15, 0))

        add_visit(c3, t4, LV, D(4, 6, 9, 0))
        add_visit(c5, t4, LV, D(4, 6,11, 0))
        add_visit(c6, t4, LV, D(4, 6,15, 0))

        add_visit(c4, t5, LV, D(4, 6, 9, 0))

        # ------------------------------------------------------------------
        # MARTES 7 ABR  (agendadas — Ricardo y Tomás muy ocupados)
        # ------------------------------------------------------------------
        add_visit(c1, t1, LV, D(4, 7, 9, 0))
        add_visit(c4, t1, RF, D(4, 7,10,30))
        add_visit(c2, t1, LV, D(4, 7,13,30))
        add_visit(c1, t1, RF, D(4, 7,15,30))

        add_visit(c1, t2, RF, D(4, 7,10, 0))
        add_visit(c4, t2, LV, D(4, 7,13, 0))

        add_visit(c6, t3, RF, D(4, 7, 9, 0))
        add_visit(c3, t3, RF, D(4, 7,11,30))
        add_visit(c5, t3, RF, D(4, 7,14,30))
        add_visit(c6, t3, RF, D(4, 7,16,30))

        add_visit(c5, t4, LV, D(4, 7, 9, 0))
        add_visit(c6, t4, LV, D(4, 7,11, 0))

        add_visit(c2, t5, RF, D(4, 7,10, 0))
        add_visit(c1, t5, LV, D(4, 7,14, 0))

        # ------------------------------------------------------------------
        # MIÉRCOLES 8 ABR  (agendadas — Camila y Andrés muy ocupados)
        # ------------------------------------------------------------------
        add_visit(c4, t1, RF, D(4, 8,10, 0))
        add_visit(c2, t1, LV, D(4, 8,14, 0))

        add_visit(c2, t2, LV, D(4, 8,10, 0))
        add_visit(c4, t2, RF, D(4, 8,11,30))
        add_visit(c1, t2, LV, D(4, 8,14,30))
        add_visit(c2, t2, RF, D(4, 8,16, 0))

        add_visit(c3, t3, RF, D(4, 8, 9, 0))
        add_visit(c5, t3, RF, D(4, 8,12, 0))

        add_visit(c6, t4, LV, D(4, 8, 9, 0))
        add_visit(c3, t4, LV, D(4, 8,11, 0))
        add_visit(c5, t4, LV, D(4, 8,13, 0))
        add_visit(c6, t4, LV, D(4, 8,15,30))

        add_visit(c4, t5, LV, D(4, 8, 9, 0))

        # ------------------------------------------------------------------
        # JUEVES 9 ABR  (agendadas — Ricardo y Tomás llenos, Camila liviana)
        # ------------------------------------------------------------------
        add_visit(c2, t1, LV, D(4, 9, 9, 0))
        add_visit(c1, t1, RF, D(4, 9,11, 0))
        add_visit(c4, t1, LV, D(4, 9,14,30))
        add_visit(c2, t1, RF, D(4, 9,16, 0))

        add_visit(c4, t2, RF, D(4, 9,10, 0))
        add_visit(c1, t2, LV, D(4, 9,13, 0))

        add_visit(c6, t3, RF, D(4, 9, 9, 0))
        add_visit(c3, t3, RF, D(4, 9,11,30))
        add_visit(c5, t3, RF, D(4, 9,14, 0))
        add_visit(c6, t3, RF, D(4, 9,16,30))

        add_visit(c5, t4, LV, D(4, 9, 9, 0))
        add_visit(c6, t4, LV, D(4, 9,11, 0))

        add_visit(c1, t5, RF, D(4, 9,10, 0))
        add_visit(c2, t5, LV, D(4, 9,14, 0))

        # ------------------------------------------------------------------
        # VIERNES 10 ABR  (agendadas — mezcla de liviano y apretado)
        # ------------------------------------------------------------------
        add_visit(c1, t1, RF, D(4,10, 9, 0))
        add_visit(c4, t1, LV, D(4,10,12, 0))

        add_visit(c2, t2, LV, D(4,10,10, 0))
        add_visit(c4, t2, RF, D(4,10,12, 0))
        add_visit(c1, t2, LV, D(4,10,15,30))

        add_visit(c3, t3, RF, D(4,10, 9, 0))
        add_visit(c5, t3, RF, D(4,10,11,30))

        add_visit(c3, t4, LV, D(4,10, 9, 0))
        add_visit(c5, t4, LV, D(4,10,11, 0))
        add_visit(c6, t4, LV, D(4,10,13, 0))
        add_visit(c3, t4, LV, D(4,10,15,30))

        add_visit(c4, t5, RF, D(4,10, 9, 0))

        db.commit()
        print("Visitas semana siguiente creadas")

        print("\nSeed completado correctamente.")

    finally:
        db.close()


if __name__ == "__main__":
    seed()