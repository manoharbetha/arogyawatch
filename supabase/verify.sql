-- Read-only. Run in the SQL editor as an administrator after loading seed.sql.
select d.district,
    (select count(*) from arogya.weather_daily w where w.district = d.district) as weather_days,
    (select count(*) from arogya.cases_weekly c where c.district = d.district) as case_weeks,
    (select count(*) from arogya.hospital_snapshots h where h.district = d.district) as facilities,
    cardinality(f.daily_rain_mm) as forecast_days,
    (select count(*) from arogya.reports r where r.district = d.district) as saved_reports,
    (select count(*) from arogya.alerts a join arogya.reports r on a.report_id = r.id
        where r.district = d.district and a.status = 'pending') as pending_alerts
from arogya.districts d left join arogya.forecast_samples f using (district)
order by d.district;
