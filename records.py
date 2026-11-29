"""Record-entry screens backed by the project's existing SQLite constraints."""
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
import re
import secrets
import sqlite3

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from dispatch import LICENSES, assign

records = Blueprint('records', __name__)

SECTIONS = {
    'People': {
        'employees': 'Employee', 'departments': 'Department',
        'assessments': 'EmployeeErgonomicAssessment', 'drivers': 'Driver',
        'driver-licenses': 'DriverLicenseCategory', 'driver-phones': 'DriverPhoneNo',
        'driver-emails': 'DriverEmail', 'overtime-fees': 'OvertimeFee',
    },
    'Fleet and delivery': {
        'vehicles': 'Vehicle', 'vehicle-body-types': 'VehicleBodyType',
        'vehicle-specifications': 'VehicleSpecification', 'orders': 'Order',
        'order-lines': 'OrderProduct', 'shipments': 'Shipment', 'shipment-stops': 'Shipment Stop',
        'shipment-allocations': 'ShipmentOrder', 'receipts': 'Delivery Receipt',
    },
    'Inventory and warehouse': {
        'warehouses': 'Warehouse', 'warehouse-leases': 'BusinessGroupWarehouse', 'zones': 'AisleZone',
        'bins': 'Inventory Location', 'packaging': 'Packaging', 'products': 'Product',
        'movements': 'Inventory Movement', 'movement-lines': 'ProductInventoryMovement',
        'movement-handlers': 'MovementEmployee',
    },
    'Partners and addresses': {
        'groups': 'Business Group', 'group-types': 'BusinessGroupType', 'group-phones': 'BusinessGroupPhoneNo',
        'group-emails': 'BusinessGroupContactEmails', 'locations': 'Business Location', 'addresses': 'Address',
        'postal-codes': 'PostalCode', 'cities': 'City', 'districts': 'District',
    },
}
TABLES = {k: t for group in SECTIONS.values() for k, t in group.items()}
LABELS = {
    'EmployeeErgonomicAssessment': 'Ergonomic assessment', 'VehicleBodyType': 'Vehicle body type',
    'VehicleSpecification': 'Vehicle specifications', 'ProductInventoryMovement': 'Movement product line',
    'MovementEmployee': 'Movement handler', 'OrderProduct': 'Order line', 'ShipmentOrder': 'Shipment allocation',
    'BusinessGroupWarehouse': 'Warehouse lease', 'AisleZone': 'Warehouse aisle and zone',
    'BusinessGroupContactEmails': 'Business group email', 'BusinessGroupPhoneNo': 'Business group phone',
    'DriverLicenseCategory': 'Driver license', 'DriverPhoneNo': 'Driver phone', 'DriverEmail': 'Driver email',
}
IDS = dict(Employee=('EM',6), Vehicle=('VH',4), Driver=('DR',4), Warehouse=('WH',3), Packaging=('PG',4),
           Product=('PR',6), **{'Business Group':('BG',4), 'Business Location':('BL',5),
           'Inventory Location':('IL',5), 'Delivery Receipt':('INV',6)})
NORMAL_PAGES = {
    'employees': ('records.employee', 'employee_id'), 'vehicles': ('vehicle_detail', 'vehicle_id'),
    'drivers': ('driver_detail', 'driver_id'), 'orders': ('order_detail', 'order_id'),
    'warehouses': ('warehouse_detail', 'warehouse_id'), 'products': ('product_detail', 'product_id'),
    'groups': ('business_group_detail', 'group_id'), 'movements': ('movement_detail', 'movement_no'),
    'receipts': ('receipt_detail', 'invoice_id'), 'shipments': ('shipment_detail', 'shipment_id'),
}
PREFERRED_LABEL = {
    'Employee': ("firstName || ' ' || lastName",),
    'Driver': ("driverFirstName || ' ' || driverLastName",),
    'Business Group': ('businessgroupName',), 'Warehouse': ('warehouseName',),
    'Business Location': ('businessgroupID', 'businesslocationType'),
    'Inventory Location': ("warehouseID || ' · aisle ' || inventorylocationAisle || ', rack ' || inventorylocationRack || ', shelf ' || inventorylocationShelf",),
    'Address': ('addressStreet', 'addressPostalCode'), 'Product': ('productName',), 'Vehicle': ('vehicleRegistrationNo', 'vehicleType'),
    'AisleZone': ('inventorylocationZone',), 'Order': ('orderTrackingNumber', 'status'),
    'Department': ('departmentName',), 'Packaging': ('packagingType',),
}
VEHICLE_GROUPS = {
    'Identification': ('bodyType','make','model','modelYear','vin'),
    'Powertrain and range': ('fuelType','transmission','driveType','axleCount','wheelbaseM','batteryCapacityKWh','estimatedRangeKm'),
    'Weights and external size': ('grossVehicleWeightKg','curbWeightKg','maxTowWeightKg','overallLengthM','overallWidthM','overallHeightM'),
    'Cargo area and access': ('cargoLengthM','cargoWidthM','cargoHeightM','rearOpeningWidthM','rearOpeningHeightM',
                              'deckHeightM','palletPositions','loadingAccess','liftgateCapacityKg','tieDownPoints'),
    'Temperature and notes': ('temperatureMinC','temperatureMaxC','specificationNotes'),
}
EMPLOYEE_GROUPS = {
    'Identity and contact': ('firstName','lastName','dateOfBirth','gender','phoneNumber','email','address',
                             'emergencyContactName','emergencyContactNumber'),
    'Assignment and employment': ('jobTitle','departmentID','warehouseID','supervisorID','driverID','employmentType',
                                  'employmentStatus','hireDate','terminationDate','contractType','experienceLevel'),
    'Compensation in USD': ('hourlyRate','baseSalary','overtimeRate'),
}
UNITS = {
    'height':'cm', 'weight':'kg', 'standingReach':'cm', 'armReach':'cm', 'shoulderHeight':'cm',
    'elbowHeight':'cm', 'maximumLiftingWeight':'kg', 'maxVehicleWeight':'kg', 'maxVehicleCapacity':'m³',
    'maxFuelLimit':'L', 'wheelbaseM':'m', 'deckHeightM':'m', 'estimatedRangeKm':'km', 'batteryCapacityKWh':'kWh',
    'temperatureMinC':'°C', 'temperatureMaxC':'°C', 'hourlyRate':'USD/hour', 'baseSalary':'USD/month',
    'overtimeRate':'USD/hour', 'lotSize':'m²', 'spaceRented':'m²', 'maxWeight':'kg',
    'maxVolume':'m³', 'unitWeight':'kg', 'unitVolume':'m³', 'packagingWeight':'kg',
}


def quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def label(name):
    names = {'bodyType': 'Body or truck configuration', 'maxVehicleWeight': 'Rated payload',
             'maxVehicleCapacity': 'Usable cargo volume', 'maxFuelLimit': 'Fuel tank',
             'grossVehicleWeightKg': 'Gross vehicle weight rating', 'vin': 'VIN',
             'driverSalary': 'Driver salary', 'assessmentDate': 'Assessment date'}
    words = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', ' ', name)
    words = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])', ' ', words)
    words = re.sub(r' (Kg|M|C|Km|K Wh)$', '', words)
    val = names.get(name, words[0].upper()+words[1:])
    unit = UNITS.get(name) or ('kg' if name.endswith('Kg') else 'm' if name.endswith('M') else None)
    return f'{val} ({unit})' if unit else val


def connect(factory, snapshot, date_format):
    records.db = factory
    records.snapshot = snapshot
    records.date_format = date_format
    return records


def table_info(conn, table):
    return list(conn.execute(f'PRAGMA table_info({quote(table)})'))


def key_fields(conn, table):
    return [x['name'] for x in sorted(table_info(conn, table), key=lambda x:x['pk']) if x['pk']]


def columns(conn, table, skip=(), prefix=''):
    info = {x['name']: x for x in table_info(conn, table)}
    ddl = conn.execute("SELECT sql FROM sqlite_schema WHERE name=?",(table,)).fetchone()[0]
    fks = defaultdict(list)
    for ref in conn.execute(f'PRAGMA foreign_key_list({quote(table)})'):
        fks[ref['id']].append(ref)
    refs = {}
    for relations in fks.values():
        cols = [r['from'] for r in relations]
        if set(cols).intersection(skip):
            continue
        target = relations[0]['table']
        keys = [r['to'] for r in relations] if relations[0]['to'] else key_fields(conn, target)
        expr = ', '.join([*(quote(k) for k in keys), *PREFERRED_LABEL.get(target, ())])
        values = []
        for result in conn.execute(f'SELECT {expr} FROM {quote(target)} ORDER BY {", ".join(map(quote, keys))}'):
            key = list(result)[:len(keys)]
            value = str(key[0]) if len(key) == 1 else json.dumps(key, separators=(',',':'))
            caption = ' · '.join(str(v) for v in result if v is not None)
            values.append((value,caption))
        refs[cols[0]] = (cols, values, LABELS.get(target,target))
        skip = (*skip, *cols[1:])
    fields=[]
    for name, fld in info.items():
        if name in skip:
            continue
        value_type = fld['type']
        expression = next((line for line in ddl.splitlines() if re.match(rf'^\s*"?{re.escape(name)}"?\s+',line)), '')
        choices = re.search(rf'\b{re.escape(name)}\s+IN\s*\(((?:\s*\'[^\']*\'\s*,?)+)\)', expression, re.I)
        ref = refs.get(name)
        field_type = 'number' if value_type in ('INTEGER','REAL') else 'text'
        if field_type == 'text':
            lc = name.lower()
            if 'dateandtime' in lc or lc in ('plannedstoparrival','actualstoparrival','plannedleavearrival','actualleavearrival'):
                field_type = 'datetime-local'
            elif lc.endswith('date') or lc == 'dateofbirth':
                field_type = 'date'
            elif lc == 'actualarrivaltime':
                field_type = 'time'
            elif lc.endswith('email') or lc == 'contactemails':
                field_type = 'email'
        fields.append(dict(
            name=prefix+name, columns=ref[0] if ref else [name], label=ref[2] if ref else label(name),
            required=bool(fld['notnull'] or fld['pk']),
            choices=ref[1] if ref else [(v,v) for v in re.findall(r"'([^']+)'", choices[1])] if choices else None,
            type=field_type, step='1' if value_type=='INTEGER' else 'any', storage=value_type,
            day_first=table not in ('Employee','EmployeeErgonomicAssessment'),
            role=name if name in ('supervisorID','bodyType','warehouseID','departmentID','vehicleType') else None,
        ))
        if name in ('supervisorID','driverID','vehicleID','businesslocationID','packagingID','inventorylocationID'):
            fields[-1]['label'] = {'supervisorID':'Direct supervisor','driverID':'Driver','vehicleID':'Vehicle',
                'businesslocationID':'Business location','packagingID':'Packaging','inventorylocationID':'Storage bin'}[name]
    return fields


def parse(fields, form):
    result = {}
    for f in fields:
        raw = form.get(f['name'], '').strip()
        if not raw:
            if f['required']:
                raise ValueError(f"Enter {f['label'].lower()}.")
            continue
        if f['choices'] is not None and not any(raw == value for value,_ in f['choices']):
            raise ValueError(f"Choose a valid value for {f['label'].lower()}.")
        if len(f['columns']) > 1:
            result.update(zip(f['columns'],json.loads(raw)))
            continue
        if f['type'] == 'number':
            try:
                value = Decimal(raw)
                if not value.is_finite() or abs(value) > 10**10 or (f['storage']=='INTEGER' and value != int(value)):
                    raise InvalidOperation
                raw = int(value) if f['storage']=='INTEGER' else float(value)
            except (InvalidOperation, ValueError):
                raise ValueError(f"Enter a valid number for {f['label'].lower()}.") from None
        elif f['type'] == 'email' and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', raw):
            raise ValueError('Enter a valid email address.')
        elif f['type'] in ('date','datetime-local','time'):
            try:
                if f['type']=='date':
                    value = date.fromisoformat(raw)
                    raw = value.strftime('%d/%m/%Y') if f['day_first'] else value.isoformat()
                elif f['type']=='datetime-local':
                    raw = datetime.strptime(raw,'%Y-%m-%dT%H:%M').strftime(records.date_format)
                else:
                    raw = datetime.strptime(raw,'%H:%M').strftime('%H:%M')
            except ValueError:
                raise ValueError(f"Enter a valid {f['label'].lower()}.") from None
        elif f['columns']==['vin']:
            raw=raw.upper()
        result[f['columns'][0]] = raw
    return result


def insert(conn, table, values):
    if not values:
        conn.execute(f'INSERT INTO {quote(table)} DEFAULT VALUES')
    else:
        names = ', '.join(map(quote,values))
        marks = ', '.join('?' for _ in values)
        conn.execute(f'INSERT INTO {quote(table)} ({names}) VALUES ({marks})',tuple(values.values()))


def next_id(conn, table):
    key=key_fields(conn,table)[0]
    prefix,width=IDS[table]
    num=conn.execute(f'SELECT coalesce(max(CAST(substr({quote(key)}, ?) AS INTEGER)),0)+1 FROM {quote(table)}',
                     (len(prefix)+1,)).fetchone()[0]
    if num>=10**width:
        raise ValueError(f'No unused {label(key).lower()} remains.')
    return f'{prefix}{num:0{width}d}'


def token_value():
    return session.setdefault('record_form_token', secrets.token_urlsafe(24))


def assert_token():
    token = request.form.get('token','')
    if not token.isascii() or not secrets.compare_digest(token_value(),token):
        abort(400)


def table_slug(kind):
    if kind not in TABLES:
        abort(404)
    return TABLES[kind]


@records.get('/add')
def hub():
    return render_template('records_hub.html', sections=SECTIONS, labels=LABELS)


@records.get('/employees')
def employees():
    conn=records.db()
    search=request.args.get('q','').strip()[:120]
    department=request.args.get('department','')
    warehouse=request.args.get('warehouse','')
    status=request.args.get('status','')
    clauses=[('e.firstName || \' \' || e.lastName || \' \' || e.employeeID || \' \' || e.jobTitle LIKE ?',f'%{search}%')]
    for term,value in (('e.departmentID = ?',department),('e.warehouseID = ?',warehouse),('e.employmentStatus = ?',status)):
        if value:
            clauses.append((term,value))
    source=' FROM Employee e JOIN Department d USING(departmentID) JOIN Warehouse w USING(warehouseID) WHERE '+ ' AND '.join(c for c,_ in clauses)
    params=tuple(v for _,v in clauses)
    total=conn.execute('SELECT count(*)'+source,params).fetchone()[0]
    pages=max(1,(total+24)//25)
    page=max(1,min(request.args.get('page',1,type=int),pages))
    data=conn.execute('SELECT e.employeeID,e.firstName,e.lastName,e.jobTitle,e.employmentStatus,d.departmentName,w.warehouseName'+source+
                      ' ORDER BY e.lastName,e.firstName,e.employeeID LIMIT 25 OFFSET ?',(*params,(page-1)*25)).fetchall()
    return render_template('employees.html',rows=data,total=total,page=page,pages=pages,
                           filters=dict(q=search,department=department,warehouse=warehouse,status=status),
                           departments=conn.execute('SELECT * FROM Department ORDER BY departmentName').fetchall(),
                           warehouses=conn.execute('SELECT warehouseID,warehouseName FROM Warehouse ORDER BY warehouseName').fetchall(),
                           statuses=('Active','Inactive','Suspended','Terminated'))


@records.get('/employees/<employee_id>')
def employee(employee_id):
    conn=records.db()
    e=conn.execute("""SELECT e.*, d.departmentName, w.warehouseName,
          s.firstName || ' ' || s.lastName AS supervisorName FROM Employee e
          JOIN Department d USING(departmentID) JOIN Warehouse w USING(warehouseID)
          LEFT JOIN Employee s ON s.employeeID=e.supervisorID WHERE e.employeeID=?""",(employee_id,)).fetchone()
    if e is None:
        abort(404)
    latest=conn.execute('SELECT * FROM EmployeeLatestErgonomics WHERE employeeID=?',(employee_id,)).fetchone()
    history=conn.execute('SELECT * FROM EmployeeErgonomicAssessment WHERE employeeID=? ORDER BY assessmentDate DESC',(employee_id,))
    reports=conn.execute('SELECT employeeID, firstName, lastName, jobTitle FROM Employee WHERE supervisorID=? ORDER BY lastName,firstName',(employee_id,))
    moves=conn.execute('SELECT m.* FROM MovementEmployee e JOIN "Inventory Movement" m USING(movementNo) WHERE e.employeeID=? ORDER BY movementNo DESC LIMIT 12',(employee_id,))
    return render_template('employee.html',employee=e,groups=EMPLOYEE_GROUPS,latest=latest,history=list(history),
                           reports=list(reports),moves=list(moves),label=label)


@records.get('/records/<kind>')
def directory(kind):
    table=table_slug(kind)
    conn=records.db()
    keys=key_fields(conn,table)
    display=keys if kind in ('employees','assessments') else [x['name'] for x in table_info(conn,table)][:9]
    page=max(1,request.args.get('page',1,type=int))
    q=request.args.get('q','').strip()[:100]
    where=' OR '.join(f'CAST({quote(k)} AS TEXT) LIKE ?' for k in display)
    params=tuple(f'%{q}%' for _ in display)
    total=conn.execute(f'SELECT count(*) FROM {quote(table)} WHERE {where}',params).fetchone()[0]
    pages=max(1,(total+24)//25)
    page=min(page,pages)
    data=conn.execute(f'SELECT * FROM {quote(table)} WHERE {where} ORDER BY {", ".join(map(quote,keys))} LIMIT 25 OFFSET ?',
                      (*params,(page-1)*25))
    return render_template('records_directory.html',kind=kind,table=LABELS.get(table,table),rows=list(data),
                           keys=keys,display=display,page=page,pages=pages,total=total,q=q,label=label)


def flow_fields(conn, kind, table):
    key=key_fields(conn,table)[0]
    skip=(key,) if table in IDS else ()
    if kind=='vehicles':
        core=columns(conn,table,(*skip,'deliveryCount'))
        spec=columns(conn,'VehicleSpecification',('vehicleID',),'spec_')
        body=next(f for f in spec if f['role']=='bodyType')
        body['choices']=[(r['bodyType'], f'{r["vehicleType"]} · {r["bodyType"]}')
                          for r in conn.execute('SELECT * FROM VehicleBodyType ORDER BY vehicleType,bodyType')]
        return [('Registration and rated capacity',core),*((name,[f for f in spec if f['columns'][0] in fields])
                                                              for name,fields in VEHICLE_GROUPS.items())]
    if kind=='vehicle-specifications':
        spec=columns(conn,table)
        body=next(f for f in spec if f['role']=='bodyType')
        body['choices']=[(r['bodyType'],f'{r["vehicleType"]} · {r["bodyType"]}')
                         for r in conn.execute('SELECT * FROM VehicleBodyType ORDER BY vehicleType,bodyType')]
        vehicles=next(f for f in spec if f['columns']==['vehicleID'])
        existing={r[0] for r in conn.execute('SELECT vehicleID FROM VehicleSpecification')}
        vehicles['choices']=[entry for entry in vehicles['choices'] if entry[0] not in existing]
        return [('Vehicle', [vehicles]),*((name,[f for f in spec if f['columns'][0] in fields])
                                           for name,fields in VEHICLE_GROUPS.items())]
    if kind=='employees':
        core=columns(conn,table,skip)
        assessment=columns(conn,'EmployeeErgonomicAssessment',('employeeID',),'assessment_')
        for f in assessment:
            f['required']=False
        return [*((name,[f for f in core if f['columns'][0] in fields]) for name,fields in EMPLOYEE_GROUPS.items()),
                 ('Optional first ergonomic assessment',assessment)]
    if kind=='movements':
        return [('Movement details',columns(conn,table,('movementNo',))),
                ('First product line',columns(conn,'ProductInventoryMovement',('movementNo',),'line_')),
                ('Optional employee handler', [dict(f,required=False) for f in
                    columns(conn,'MovementEmployee',('movementNo',),'handler_')])]
    if kind=='shipment-allocations':
        skip=('quantityAllocatedPerProduct',)
    if kind=='order-lines':
        skip=('unitPriceAtOrder',)
    if kind=='shipment-stops':
        skip=('shipmentStopNo','expectedStopSequence','actualStopSequence','actualStopArrival','actualLeaveArrival',
              'shipmentstopStatus','shipmentstopActionType','handlingQuantity')
    if kind=='receipts':
        return [('Order and receipt', columns(conn,table,(*skip,'receiptTaxFee','businessgroupID')))]
    return [('Record details', columns(conn,table,skip))]


@records.route('/add/<kind>', methods=['GET','POST'])
def new(kind):
    table=table_slug(kind)
    if kind=='orders':
        return redirect(url_for('order_new'))
    if kind=='shipments':
        return redirect(url_for('records.plan'))
    conn=records.db()
    groups=flow_fields(conn,kind,table)
    form=request.form if request.method=='POST' else request.args
    error=None
    if request.method=='POST':
        assert_token()
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                vals=[parse(fields,form) for _,fields in groups]
                saved=save(conn,kind,table,vals,form,groups)
        except (ValueError,sqlite3.IntegrityError) as exc:
            error=str(exc)
        except sqlite3.OperationalError as exc:
            if 'locked' not in str(exc):
                raise
            error='The database is busy. Try saving again in a moment.'
        else:
            session.pop('record_form_token',None)
            flash(f'{LABELS.get(table,table)} saved to SQLite.')
            if kind in NORMAL_PAGES:
                endpoint, argument=NORMAL_PAGES[kind]
                return redirect(url_for(endpoint,**{argument:saved}),code=303)
            if kind=='assessments':
                return redirect(url_for('records.employee',employee_id=saved),code=303)
            return redirect(url_for('records.directory',kind=kind,q=saved),code=303)
    return render_template('record_new.html',kind=kind,title=LABELS.get(table,table),groups=groups,
                           form=form,token=token_value(),error=error), 400 if error else 200


@records.get('/plan-shipment')
def plan():
    conn=records.db()
    q=request.args.get('q','')[:100].strip()
    data=conn.execute("""SELECT o.orderID,o.orderTrackingNumber,b.businessgroupName FROM "Order" o
       JOIN "Business Location" l USING(businesslocationID) JOIN "Business Group" b USING(businessgroupID)
       WHERE o.status='Pending' AND o.orderType IN ('Delivery','Exchange')
         AND NOT EXISTS(SELECT 1 FROM ShipmentOrder so WHERE so.orderID=o.orderID)
         AND (o.orderTrackingNumber LIKE ? OR b.businessgroupName LIKE ?) ORDER BY o.orderID DESC LIMIT 50""",
                      (f'%{q}%',f'%{q}%')).fetchall()
    return render_template('plan_shipment.html', rows=data,q=q)


def save(conn,kind,table,groups,form,fields):
    main=groups[0]
    if table in IDS:
        main[key_fields(conn,table)[0]]=next_id(conn,table)
    if kind=='vehicles':
        main['deliveryCount']=0
        spec={k:v for group in groups[1:] for k,v in group.items()}
        if spec.get('bodyType','').startswith('Refrigerated') and 'temperatureMinC' not in spec:
            raise ValueError('Enter the supported temperature range for a refrigerated vehicle.')
        if spec.get('fuelType')=='Electric' and main['maxFuelLimit'] != 0:
            raise ValueError('An electric vehicle has no fuel tank. Enter 0 litres.')
        insert(conn,table,main)
        insert(conn,'VehicleSpecification',{'vehicleID':main['vehicleID'],**spec})
    elif kind=='vehicle-specifications':
        spec={k:v for group in groups for k,v in group.items()}
        if spec['bodyType'].startswith('Refrigerated') and 'temperatureMinC' not in spec:
            raise ValueError('Enter the supported temperature range for a refrigerated vehicle.')
        insert(conn,table,spec)
    elif kind=='employees':
        record={k:v for group in groups[:-1] for k,v in group.items()}
        insert(conn,table,record)
        if groups[-1]:
            if 'assessmentDate' not in groups[-1]:
                raise ValueError('Enter the date for the initial ergonomic assessment.')
            insert(conn,'EmployeeErgonomicAssessment',{'employeeID':record['employeeID'],**groups[-1]})
    elif kind=='movements':
        lines=[groups[1]]
        product_options=fields[1][1][0]['choices']
        for product,qty in zip(form.getlist('extra_product'),form.getlist('extra_quantity'),strict=True):
            if not product and not qty:
                continue
            if not any(product==value for value,_ in product_options) or not re.fullmatch('[1-9][0-9]{0,3}',qty):
                raise ValueError('Each additional line needs a product and a quantity from 1 to 9,999.')
            lines.append(dict(productID=product,quantityPerProductType=int(qty)))
        if len({v['productID'] for v in lines})!=len(lines):
            raise ValueError('Add each product only once per movement.')
        movement=save_movement(conn,main,lines)
        if groups[2]:
            insert(conn,'MovementEmployee',{'movementNo':movement,**groups[2]})
        return movement
    elif kind=='shipment-allocations':
        order=conn.execute("""SELECT o.*, l.businessgroupID FROM "Order" o JOIN "Business Location" l USING(businesslocationID)
          WHERE o.orderID=? AND o.status='Pending' AND o.orderType IN ('Delivery','Exchange')
            AND NOT EXISTS (SELECT 1 FROM ShipmentOrder WHERE orderID=o.orderID)""",(main['orderID'],)).fetchone()
        if order is None:
            raise ValueError('Choose a pending delivery or exchange that has not already been allocated.')
        assign(conn,order,dict(mode='existing',shipment=main['shipmentID']),records.snapshot,records.date_format)
    elif kind=='shipment-stops':
        save_stop(conn,main)
    elif kind=='receipts':
        save_receipt(conn,main)
    else:
        cross_checks(conn,kind,main)
        insert(conn,table,main)
    first=key_fields(conn,table)[0]
    return main.get(first,'')


def check_bin_stock(conn, location):
    # Stock and capacity use the same sign and per-unit measures as the baseline audit.
    rows=conn.execute("""SELECT pm.productID,
        sum(CASE m.inventorymovementType WHEN 'Outbound' THEN -pm.quantityPerProductType WHEN 'Transfer' THEN 0
            ELSE pm.quantityPerProductType END) OVER (PARTITION BY pm.productID ORDER BY
            substr(m.dateAndTime,7,4)||substr(m.dateAndTime,4,2)||substr(m.dateAndTime,1,2)||substr(m.dateAndTime,11),m.movementNo) AS units,
        CASE m.inventorymovementType WHEN 'Outbound' THEN -pm.quantityPerProductType WHEN 'Transfer' THEN 0 ELSE pm.quantityPerProductType END AS delta,
        p.unitWeight,p.unitVolume,m.dateAndTime,m.movementNo
        FROM ProductInventoryMovement pm JOIN "Inventory Movement" m USING(movementNo)
        JOIN Product p USING(productID) WHERE m.inventorylocationID=? AND m.inventorymovementStatus='Completed'
        ORDER BY substr(m.dateAndTime,7,4)||substr(m.dateAndTime,4,2)||substr(m.dateAndTime,1,2)||substr(m.dateAndTime,11),m.movementNo""",(location,))
    limits=conn.execute('SELECT maxWeight,maxVolume FROM "Inventory Location" WHERE inventorylocationID=?',(location,)).fetchone()
    kg=m3=0
    for r in rows:
        if r['units']<0:
            raise ValueError(f'The movement would make stock negative for {r["productID"]}.')
        kg+=r['delta']*r['unitWeight']
        m3+=r['delta']*(r['unitVolume'] if r['unitVolume'] is not None else .0025)
        if kg>limits['maxWeight']+.000001 or m3>limits['maxVolume']+.000001:
            raise ValueError('The movement would exceed the storage bin weight or volume limit.')


def save_movement(conn,values,lines):
    if values['inventorymovementType']=='Outbound' and values['inventorymovementStatus']=='Completed':
        raise ValueError('A completed outbound movement must be recorded with its shipment pickup. Use Complete delivery.')
    return insert_movement(conn,values,lines)


def insert_movement(conn,values,lines):
    for line in lines:
        place=conn.execute('SELECT inventorylocationID FROM Product WHERE productID=?',(line['productID'],)).fetchone()
        if not place or place[0]!=values['inventorylocationID']:
            raise ValueError(f'{line["productID"]} must be assigned to the selected bin.')
    number=conn.execute('SELECT coalesce(max(movementNo),0)+1 FROM "Inventory Movement"').fetchone()[0]
    insert(conn,'Inventory Movement', dict(movementNo=number,**values))
    for line in lines:
        insert(conn,'ProductInventoryMovement',dict(movementNo=number,**line))
    if values['inventorymovementStatus']=='Completed':
        check_bin_stock(conn,values['inventorylocationID'])
    return number


def save_stop(conn,values):
    row=conn.execute('SELECT shipmentStatus FROM Shipment WHERE shipmentID=?',(values['shipmentID'],)).fetchone()
    if not row or row[0]!='Planned':
        raise ValueError('Stops can be appended to a planned route.')
    prior=conn.execute("""SELECT * FROM "Shipment Stop" WHERE shipmentID=?
        ORDER BY CAST(expectedStopSequence AS INTEGER) DESC LIMIT 1""",(values['shipmentID'],)).fetchone()
    if not prior or datetime.strptime(values['plannedStopArrival'],records.date_format)<=datetime.strptime(prior['plannedLeaveArrival'],records.date_format):
        raise ValueError('The new stop must begin after the preceding stop has ended.')
    group=conn.execute('SELECT businessgroupID FROM "Business Location" WHERE businesslocationID=?',(prior['businesslocationID'],)).fetchone()
    place=conn.execute('SELECT businessgroupID,addressLatitude FROM "Business Location" WHERE businesslocationID=?',(values['businesslocationID'],)).fetchone()
    if not place or place[0]!=group[0] or place[1] is None:
        raise ValueError('Choose an addressed stop for the same business group.')
    if conn.execute('SELECT 1 FROM "Shipment Stop" WHERE shipmentID=? AND businesslocationID=? AND shipmentstopActionType=\'Delivery\'',
                    (values['shipmentID'],values['businesslocationID'])).fetchone():
        raise ValueError('This route already has a delivery stop at that site.')
    values.update(shipmentStopNo=prior['shipmentStopNo']+1,expectedStopSequence=str(int(prior['expectedStopSequence'])+1),
                  shipmentstopStatus='Pending',shipmentstopActionType='Delivery',handlingQuantity=0)
    insert(conn,'Shipment Stop',values)


def save_receipt(conn,values):
    oid=values['orderID']
    order=conn.execute("""SELECT o.*,l.businessgroupID,round(o.deliveryFee*.11,2) AS tax FROM "Order" o
                         JOIN "Business Location" l USING (businesslocationID) WHERE o.orderID=?""",(oid,)).fetchone()
    legs=conn.execute("""SELECT s.shipmentStatus, s.shipmentID, ss.actualLeaveArrival
        FROM ShipmentOrder so JOIN Shipment s USING(shipmentID)
        LEFT JOIN "Shipment Stop" ss ON ss.shipmentID=so.shipmentID AND ss.businesslocationID=?
          AND ss.shipmentstopActionType='Delivery' AND ss.shipmentstopStatus='Completed'
        WHERE so.orderID=?""",(order['businesslocationID'],oid)).fetchall() if order else []
    if not order or order['status'] not in ('Delivered','Returned') or not legs or any(
            r['shipmentStatus']!='Completed' or not r['actualLeaveArrival'] for r in legs):
        raise ValueError('A receipt requires a delivered or returned order with all its deliveries completed.')
    final=max(legs,key=lambda r:datetime.strptime(r['actualLeaveArrival'],records.date_format))
    if values['shipmentID']!=final['shipmentID'] or datetime.strptime(values['receiptDateAndTime'],records.date_format)<datetime.strptime(final['actualLeaveArrival'],records.date_format):
        raise ValueError('Use the final completed shipment and a receipt time on or after its handoff.')
    values.update(businessgroupID=order['businessgroupID'],receiptTaxFee=order['tax'])
    insert(conn,'Delivery Receipt',values)


def cross_checks(conn,kind,row):
    if kind=='products' and row.get('packagingID'):
        pack=conn.execute('SELECT * FROM Packaging WHERE packagingID=?',(row['packagingID'],)).fetchone()
        if pack and (pack['unitsPerPackage'] is None or pack['unitsPerPackage']*row['unitWeight']>pack['maxWeight']
                    or (pack['packagingType']!='Pallet' and pack['unitsPerPackage']*(row.get('unitVolume') or .0025)
                        >pack['length']*pack['width']*pack['height']/1000000+.000001)):
            raise ValueError('The selected packaging cannot hold that quantity, weight, or volume.')
    if kind=='warehouse-leases':
        total=conn.execute("""SELECT w.lotSize - coalesce(sum(l.spaceRented),0) FROM Warehouse w
          LEFT JOIN BusinessGroupWarehouse l USING(warehouseID) WHERE w.warehouseID=? GROUP BY w.warehouseID""",(row['warehouseID'],)).fetchone()
        if total and row['spaceRented']>total[0]+.000001:
            raise ValueError('This lease exceeds the warehouse area still available.')
    if kind=='drivers' and row.get('vehicleID'):
        raise ValueError('Create the driver without a vehicle, add their license, then assign the pair through shipment planning.')
    if kind=='order-lines':
        order=conn.execute("""SELECT o.status,l.businessgroupID FROM "Order" o JOIN "Business Location" l USING(businesslocationID)
            WHERE o.orderID=? AND NOT EXISTS(SELECT 1 FROM ShipmentOrder WHERE orderID=o.orderID)""",(row['orderID'],)).fetchone()
        product=conn.execute('SELECT businessgroupID,productUnitPrice FROM Product WHERE productID=?',(row['productID'],)).fetchone()
        if not order or order['status']!='Pending' or not product or order['businessgroupID']!=product['businessgroupID']:
            raise ValueError('Lines may be added to unallocated pending orders for products of that business group.')
        row['unitPriceAtOrder']=product['productUnitPrice']
    if kind=='movement-lines':
        movement=conn.execute('SELECT * FROM "Inventory Movement" WHERE movementNo=?',(row['movementNo'],)).fetchone()
        product=conn.execute('SELECT inventorylocationID FROM Product WHERE productID=?',(row['productID'],)).fetchone()
        if not movement or movement['inventorymovementStatus']!='Pending' or not product or product[0]!=movement['inventorylocationID']:
            raise ValueError('Add lines only to a pending movement and choose products in its storage bin.')


@records.after_request
def no_cache(response):
    response.headers['Cache-Control']='no-store'
    return response

@records.route('/shipments/<shipment_id>/complete', methods=['GET','POST'])
def complete(shipment_id):
    conn=records.db()
    plan=completion_plan(conn,shipment_id)
    if plan is None:
        abort(404)
    shipment,order,stops=plan
    defaults={'dispatch': shipment['plannedDispatchDateAndTime'],
              'pickup_arrival':stops[0]['plannedStopArrival'], 'pickup_departure':stops[0]['plannedLeaveArrival'],
              'delivery_arrival':stops[1]['plannedStopArrival'], 'delivery_departure':stops[1]['plannedLeaveArrival']}
    dates={k:datetime.strptime(v,records.date_format).isoformat(timespec='minutes') for k,v in defaults.items()}
    error=None
    if request.method=='POST':
        assert_token()
        try:
            times={k:datetime.strptime(request.form.get(k,''),'%Y-%m-%dT%H:%M') for k in dates}
        except ValueError:
            error='Fill in all five actual timestamps.'
        else:
            try:
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    invoice=complete_delivery(conn,shipment_id,times)
            except (ValueError,sqlite3.IntegrityError) as exc:
                error=str(exc)
            except sqlite3.OperationalError as exc:
                if 'locked' not in str(exc):
                    raise
                error='The database is busy. Try saving again in a moment.'
            else:
                session.pop('record_form_token',None)
                flash('Delivery completed. The outbound inventory and receipt were saved together.')
                return redirect(url_for('receipt_detail',invoice_id=invoice),code=303)
        dates=request.form
    return render_template('complete_delivery.html',shipment=shipment,order=order,dates=dates,
                           error=error,token=token_value()),400 if error else 200


def completion_plan(conn,shipment_id):
    shipment=conn.execute("SELECT * FROM Shipment WHERE shipmentID=? AND shipmentStatus='Planned'",(shipment_id,)).fetchone()
    if not shipment:
        return None
    orders=conn.execute("""SELECT o.*,so.quantityAllocatedPerProduct,l.businessgroupID FROM "Order" o
          JOIN ShipmentOrder so USING(orderID) JOIN "Business Location" l USING(businesslocationID)
          WHERE so.shipmentID=?""",(shipment_id,)).fetchall()
    stops=conn.execute("""SELECT * FROM "Shipment Stop" WHERE shipmentID=?
         ORDER BY CAST(expectedStopSequence AS INTEGER)""",(shipment_id,)).fetchall()
    if (len(orders)!=1 or orders[0]['orderType']!='Delivery' or orders[0]['status']!='Pending' or len(stops)!=2
            or [s['shipmentstopActionType'] for s in stops]!=['Pickup','Delivery']
            or stops[1]['businesslocationID']!=orders[0]['businesslocationID']
            or conn.execute('SELECT count(*) FROM ShipmentOrder WHERE orderID=?',(orders[0]['orderID'],)).fetchone()[0]!=1):
        return None
    return shipment,orders[0],stops


def complete_delivery(conn,shipment_id,times):
    plan=completion_plan(conn,shipment_id)
    if not plan:
        raise ValueError('Live completion supports a planned route with one fully allocated pending delivery and two stops.')
    shipment,order,stops=plan
    if (times['dispatch']<datetime.strptime(order['orderDateAndTime'],records.date_format)
          or not times['dispatch']<times['pickup_arrival']<=times['pickup_departure']<times['delivery_arrival']<=times['delivery_departure']):
        raise ValueError('Actual timestamps must follow dispatch, pickup arrival, pickup departure, delivery arrival, and delivery departure.')
    items=conn.execute("""SELECT p.productID,p.inventorylocationID,op.productQuantity
        FROM OrderProduct op JOIN Product p USING(productID) WHERE op.orderID=?""",(order['orderID'],)).fetchall()
    total=sum(x['productQuantity'] for x in items)
    if total!=order['quantityAllocatedPerProduct'] or not total:
        raise ValueError('The shipment must contain the full order quantity.')
    lines=defaultdict(list)
    for item in items:
        if not item['inventorylocationID']:
            raise ValueError(f'Assign a bin to {item["productID"]} before recording its pickup.')
        lines[item['inventorylocationID']].append(dict(productID=item['productID'],quantityPerProductType=item['productQuantity']))
    for location, movement_lines in lines.items():
        insert_movement(conn,dict(inventorylocationID=location,inventorymovementType='Outbound',
                                  inventorymovementStatus='Completed',
                                  dateAndTime=times['pickup_departure'].strftime(records.date_format)),movement_lines)
    for suffix,stop in zip(('pickup','delivery'),stops):
        conn.execute("""UPDATE "Shipment Stop" SET actualStopSequence=expectedStopSequence, actualStopArrival=?,
            actualLeaveArrival=?,shipmentstopStatus='Completed',handlingQuantity=?
            WHERE shipmentID=? AND shipmentStopNo=?""",
            (times[f'{suffix}_arrival'].strftime(records.date_format), times[f'{suffix}_departure'].strftime(records.date_format),
             total, shipment_id, stop['shipmentStopNo']))
    conn.execute("""UPDATE Shipment SET shipmentStatus='Completed',actualDispatchDateAndTime=?,actualArrivalTime=?
                 WHERE shipmentID=?""",(times['dispatch'].strftime(records.date_format),times['delivery_departure'].strftime('%H:%M'),shipment_id))
    conn.execute("UPDATE \"Order\" SET status='Delivered' WHERE orderID=?",(order['orderID'],))
    conn.execute('UPDATE Vehicle SET deliveryCount=coalesce(deliveryCount,0)+1 WHERE vehicleID=?',(shipment['vehicleID'],))
    values=dict(invoiceID=next_id(conn,'Delivery Receipt'),orderID=order['orderID'],shipmentID=shipment_id,
                receiptDateAndTime=times['delivery_departure'].strftime(records.date_format))
    save_receipt(conn,values)
    return values['invoiceID']
