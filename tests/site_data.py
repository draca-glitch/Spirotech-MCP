"""The invented account the tests read: Brf Exempel with two degassers. Nothing here is from a real site."""
USER = 'anna@example.com'
PASSWORD = 'correct-horse-9'

MESSAGES = {
    'superior_states_dictionary_1_sup': 'Standby', 'superior_states_dictionary_2_sup': 'Degassing',
    'automatic_dictionary_sup': 'Automatic mode', 'problems_dictionary_0_sup': 'No error',
    'problems_dictionary_19_sup': 'Pressure sensor fault', 'problems_dictionary_33_sup': 'Pressure drop inlet too low',
    'work_events_dictionary_2_sup': 'Periodic pump test', 'work_events_dictionary_3_sup': 'Degassing start',
    'work_events_dictionary_4_sup': 'Degassing stop', 'value_incorrect_sup': 'incorrect',
}


def device(n, serial, name, connected=1):
    return {'id': 500 + n, 'serial': serial, 'devicetypeid_fk': 3, 'dtype': 'S400', 'device_type_name': 'superior',
            'installer': USER, 'address': 'Exempelgatan 1', 'comment': name, 'enduser': '', 'firmware': 'SPR0',
            'send_alarms': 1, 'connected': connected}


DEVICES = [device(1, 'S990000001', 'Källare värme'), device(2, 'S990000002', 'Källare kyla', connected=0)]


def live(serial):
    return {
        'type': 3, 'dtype': 'S400', 'firmware': 'SPR0', 'status': 'online', 'date': 1767268800,
        'getSRN': serial, 'getALM': '0', 'getALM_full': 'problems_dictionary_0_sup', 'getWRN': '0', 'getWRN_full': '',
        'getMAW_full': 'automatic_dictionary_sup', 'getWST': 'superior_states_dictionary_1_sup', 'getSPR': '1.8',
        'getMSP': '3.0', 'getDSP': '1.5', 'getREP': '1.2', 'getTDT': '120h 5min', 'getTRT': '1h 2min', 'getRVO': '17 L',
        'getDAT': '12:00:30 01.01.2026', 'getFIR': 'SPR0', 'getDT1_full': '22:00 - --:--', 'getDT2_full': '',
        'getBK1_full': 'value_incorrect_sup', 'getXYZ': '7',
        'getDE1': '1', 'getDH1': '22', 'getDM1': '0', 'getPE1': '0', 'getPH1': '7', 'getPM1': '0',
        'getDBW': '0', 'getBE1': '0', 'getBD1': '0', 'getBM1': '0', 'getKD1': '0', 'getKM1': '0',
        'getMOP': '0.8', 'getMMP': '4.2', 'getRAV': '30', 'getMED': '0', 'getADD': '60', 'getLDP': '0.1', 'getMRF': '0.9',
        'getVT9': '15', 'getIFT': '',
        'getWHP_page': 1, 'getWHP_total_pages': 12,
        'getWHP_py3': [{'date': '01.01.2026 10:10', 'event': 'work_events_dictionary_4_sup', 'id': '4', 'time': ''},
                       {'date': '01.01.2026 10:00', 'event': 'work_events_dictionary_3_sup', 'id': '3', 'time': ''},
                       {'date': '01.01.2026 10:00', 'event': 'work_events_dictionary_2_sup', 'id': '2', 'time': ''},
                       {'date': '31.12.2025 22:15', 'event': 'work_events_dictionary_4_sup', 'id': '4', 'time': ''}],
        'getEHP_page': 1, 'getEHP_total_pages': 1,
        'getEHP_py3': [{'date': '05.03.2025 22:00', 'error': 'problems_dictionary_33_sup', 'id': '83', 'isWarning': 1},
                       {'date': '09.10.2024 10:12', 'error': 'problems_dictionary_19_sup', 'id': '19', 'isWarning': 0}],
        'getWDS': [0, 3, 0, 5, 0, 0, 0, 24, 9, 2026], 'getMDS': [1] * 31 + [24, 2, 2026],
        'getYDS': [4, 5, 6, 0, 0, 0, 0, 0, 0, 0, 0, 0, 24, 2026],
    }
