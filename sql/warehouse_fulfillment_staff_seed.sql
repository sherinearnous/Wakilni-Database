PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

UPDATE Department
SET description = 'Supervisors and cross-trained associates who unload vehicles, put stock on shelves, pick and pack orders, and move orders to and from vehicles.'
WHERE departmentID = 'OPS';

-- The original three warehouse-floor titles represent one job at Wakilni.
UPDATE Employee
SET jobTitle = 'Warehouse fulfillment associate',
    departmentID = 'OPS',
    employmentStatus = CASE
        WHEN employmentStatus = 'Active' AND warehouseID IN (
            SELECT warehouseID FROM Warehouse WHERE operationalStatus = 'Closed'
        ) THEN 'Inactive'
        ELSE employmentStatus
    END
WHERE CAST(substr(employeeID, 3) AS INTEGER) BETWEEN 1 AND 98
  AND (departmentID, jobTitle) IN (
      ('RECV', 'Inventory receiver'), ('PICK', 'Warehouse picker'), ('PICK', 'Packing associate')
  );

DELETE FROM Department
WHERE departmentID IN ('PICK', 'RECV')
  AND NOT EXISTS (SELECT 1 FROM Employee e WHERE e.departmentID = Department.departmentID);

-- Synthetic staffing follows the relative workload of the demo facilities.
WITH RECURSIVE
staffing(warehouseID, additional_staff) AS (
    VALUES ('WH001',36),('WH002',44),('WH003',20),('WH004',32),('WH005',24),
           ('WH006',24),('WH007',40),('WH008',12),('WH009',40),('WH010',16),
           ('WH011',36),('WH012',28),('WH013',8),('WH014',20)
),
numbers(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM numbers WHERE n<44),
given_names(n, name) AS (
    VALUES (0,'Nour'),(1,'Lea'),(2,'Tarek'),(3,'Jana'),(4,'Karim'),(5,'Maya'),
           (6,'Samir'),(7,'Dima'),(8,'Rayan'),(9,'Layal'),(10,'Sami'),(11,'Mira'),
           (12,'Elias'),(13,'Farah'),(14,'Omar'),(15,'Rita'),(16,'Yara'),(17,'Fadi'),
           (18,'Lina'),(19,'Ziad'),(20,'Samar'),(21,'Nabil'),(22,'Hiba'),(23,'Rami')
),
family_names(n, name) AS (
    VALUES (0,'Haddad'),(1,'Nassar'),(2,'Mansour'),(3,'Khoury'),(4,'Saad'),
           (5,'Karam'),(6,'Salem'),(7,'Hakim'),(8,'Awad'),(9,'Rahme'),
           (10,'Fares'),(11,'Hanna'),(12,'Sayegh'),(13,'Jaber'),(14,'Farah'),
           (15,'Khalil'),(16,'Daher'),(17,'Nader'),(18,'Zein')
),
roster AS (
    SELECT w.warehouseID, w.operationalStatus, n.n AS position,
           98 + row_number() OVER (ORDER BY w.warehouseID, n.n) AS staff_no,
           (SELECT min(e.employeeID) FROM Employee e
            WHERE e.warehouseID = w.warehouseID AND e.jobTitle = 'Warehouse supervisor') AS supervisorID
    FROM staffing s JOIN Warehouse w USING (warehouseID) JOIN numbers n ON n.n <= s.additional_staff
),
profiles AS (
    SELECT r.*, g.name AS given_name, f.name AS family_name,
           CASE WHEN position % 9 = 0 THEN 'Part-time' ELSE 'Full-time' END AS work_type,
           CASE WHEN position % 9 = 0 THEN 7.50 ELSE 7.75 + (staff_no % 11) * .35 END AS wage
    FROM roster r
    JOIN given_names g ON g.n = (r.staff_no * 7) % 24
    JOIN family_names f ON f.n = (r.staff_no * 11 + r.staff_no / 24) % 19
)
INSERT INTO Employee (
    employeeID, firstName, lastName, dateOfBirth, phoneNumber, email,
    jobTitle, departmentID, warehouseID, supervisorID, employmentType,
    employmentStatus, hireDate, contractType, experienceLevel, hourlyRate, baseSalary, overtimeRate
)
SELECT printf('EM%06d', staff_no), given_name, family_name,
       printf('%04d-%02d-%02d', 1973 + (staff_no * 7) % 30, 1 + (staff_no * 5) % 12, 1 + (staff_no * 13) % 28),
       printf('55503%04d', staff_no), printf('wakilni-floor-%04d@example.invalid', staff_no),
       'Warehouse fulfillment associate', 'OPS', warehouseID, supervisorID, work_type,
       CASE operationalStatus WHEN 'Closed' THEN 'Inactive' ELSE 'Active' END,
       printf('%04d-%02d-%02d', 2020 + position % 6, 1 + (staff_no * 7) % 12, 1 + (staff_no * 3) % 28),
       CASE WHEN work_type = 'Part-time' THEN 'Fixed-term' ELSE 'Permanent' END,
       CASE WHEN position % 6 IN (0,1) THEN 'Senior'
            WHEN position % 6 IN (2,3) THEN 'Intermediate' ELSE 'Junior' END,
       round(wage, 2), round(wage * CASE work_type WHEN 'Part-time' THEN 80 ELSE 160 END, 2), round(wage * 1.5, 2)
FROM profiles;

-- Measurements are synthetic inputs suitable for the later simulation.
WITH profile AS (
    SELECT employeeID, CAST(substr(employeeID,3) AS INTEGER) AS n,
           153 + (CAST(substr(employeeID,3) AS INTEGER)*17 % 39) AS height
    FROM Employee WHERE email LIKE 'wakilni-floor-%@example.invalid'
)
INSERT INTO EmployeeErgonomicAssessment (
    employeeID, assessmentDate, height, weight, standingReach, armReach, shoulderHeight,
    elbowHeight, maximumLiftingWeight, dominantHand, physicalRestrictions, liftingConditions
)
SELECT employeeID, date('2026-09-01', printf('+%d days', n % 65)), height,
       round(height * .45 - 12 + (n * 7 % 33), 1),
       round(height * 1.245 + (n % 11) * .55, 1),
       round(height * .39 + (n % 9 - 4) * .5, 1),
       round(height * .81, 1), round(height * .62, 1), 8 + (n * 3 % 13),
       CASE WHEN n % 29 = 0 THEN 'Ambidextrous' WHEN n % 8 = 0 THEN 'Left' ELSE 'Right' END,
       CASE WHEN n % 17 = 0 THEN 'Use a cart for extended carries' END,
       'Synthetic one-time lift at waist height using both hands; not a workplace limit.'
FROM profile;

-- Each movement keeps one responsible person. Both directions use the same local roster.
WITH movements AS (
    SELECT m.movementNo, i.warehouseID, m.inventorymovementType,
           row_number() OVER (PARTITION BY i.warehouseID, m.inventorymovementType ORDER BY
               substr(m.dateAndTime,7,4), substr(m.dateAndTime,4,2), substr(m.dateAndTime,1,2),
               substr(m.dateAndTime,12), m.movementNo) AS sequence
    FROM "Inventory Movement" m JOIN "Inventory Location" i USING (inventorylocationID)
    WHERE m.inventorymovementType IN ('Inbound', 'Outbound')
      AND m.inventorymovementStatus IN ('Completed', 'In Progress')
),
local_roster AS (
    SELECT employeeID, warehouseID,
           row_number() OVER (PARTITION BY warehouseID ORDER BY employeeID) AS slot,
           count(*) OVER (PARTITION BY warehouseID) AS team_size
    FROM Employee
    WHERE jobTitle = 'Warehouse fulfillment associate'
      AND (email LIKE 'wakilni-floor-%@example.invalid'
           OR CAST(substr(employeeID, 3) AS INTEGER) BETWEEN 1 AND 98)
)
INSERT INTO MovementEmployee (movementNo, employeeID)
SELECT m.movementNo, r.employeeID
FROM movements m JOIN local_roster r USING (warehouseID)
WHERE r.slot = 1 + ((m.sequence - 1) % r.team_size)
ON CONFLICT (movementNo) DO UPDATE SET employeeID = excluded.employeeID;

COMMIT;
