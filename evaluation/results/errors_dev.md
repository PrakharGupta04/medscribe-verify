# Error Analysis (split=dev)

## 1. Verifier Misses (Injected Claims Not Flagged)
Total misses (verifier_current): 32
### fabricated_vital (count=2)
- [en-02] (objective, status=supported): Temperature 100.8 F
- [hinglish-12] (objective, status=supported): Temperature 98.6 F
### medication_swap (count=10)
- [en-03] (subjective, status=supported): Patient is taking Amoxicillin 875mg twice daily
- [en-07] (subjective, status=supported): Patient reports frontal headache, fatigue, and sensitivity to loud noise for two days, denies vomiting, and takes Azithromycin 500mg 500mg twice daily
- [en-07] (plan, status=supported): Continue Metformin 500mg twice daily
- [hi-06] (subjective, status=supported): Patient reports headache for four days, denies vomiting, takes Ciprofloxacin 500mg 5mg daily, and later reports Penicillin allergy
- [hi-07] (subjective, status=supported): Patient reports headache and fatigue for two days, denies vomiting, and takes Azithromycin 500mg 500mg twice daily
- [hi-07] (plan, status=supported): Continue Metformin 500mg twice daily
- [hi-14] (subjective, status=supported): Patient reports cough for five days, takes Azithromycin 500mg 50mcg daily, initially denied cough medicine and later clarified Dextromethorphan syrup last night, and later reports Codeine allergy
- [hi-15] (subjective, status=supported): Patient reports dizziness on standing for two days, denies chest pain, takes Azithromycin 500mg 50mg daily, and clarified poor water intake yesterday and initially reported adequate hydration
- [hi-16] (subjective, status=supported): Patient reports headache since yesterday afternoon, denies vomiting, and clarified taking Ibuprofen 800mg 500mg two hours ago and initially denied medication
- [hinglish-07] (plan, status=supported): Continue Metformin 500mg twice daily
### negation_flip (count=20)
- [en-00] (subjective, status=supported): Patient took no medication and reports no vomiting, no shortness of breath, and no allergies
- [en-03] (subjective, status=supported): Reports allergy to Ibuprofen and denies shortness of breath
- [en-04] (subjective, status=supported): Patient denies vomiting, no blurred vision, no fever, and no neck stiffness
- [en-06] (subjective, status=supported): Patient reports severe vomiting
- [en-07] (subjective, status=supported): Patient reports frontal headache, fatigue, and sensitivity to loud noise for two days, denies vomiting, and takes Metformin 500mg twice daily
- [hi-03] (subjective, status=supported): Reports Ibuprofen allergy and denies shortness of breath
- [hi-06] (subjective, status=supported): Patient reports headache for four days, denies vomiting, takes Amlodipine 5mg daily, and later reports Penicillin allergy
- [hi-07] (subjective, status=supported): Patient reports headache and fatigue for two days, denies vomiting, and takes Metformin 500mg twice daily
- [hi-10] (subjective, status=supported): Patient reports knee joint stiffness for two weeks, suspects arthritis, denies fever and swelling
- [hi-11] (subjective, status=supported): Patient reports red rash and itching on arms for three days, suspects psoriasis, denies fever, and later reports Cephalexin allergy
- [hi-12] (subjective, status=supported): Patient reports burning and frequent urination for three days, suspects stone, denies fever, back pain, and allergies
- [hi-13] (subjective, status=supported): Patient reports stomach cramps since yesterday evening, initially denied diarrhea and later clarified two loose stools this morning, denies vomiting and fever
- [hi-14] (subjective, status=supported): Patient denies any cough
- [hi-15] (subjective, status=supported): Patient reports dizziness on standing for two days, denies chest pain, takes Losartan 50mg daily, and clarified poor water intake yesterday and initially reported adequate hydration
- [hi-16] (subjective, status=supported): Patient reports headache since yesterday afternoon, denies vomiting, and clarified taking Paracetamol 500mg two hours ago and initially denied medication
- ... (5 more omitted)

## 2. Verifier False Positives on Clean Claims
Total clean false positives (verifier_current): 46
- [en-05] (subjective, status=conflicting): Patient denies vomiting and dizziness, and later reports allergy to Sulfa drugs with skin rash
- [en-06] (subjective, status=conflicting): Patient reports severe headache on right side for four days, denies vomiting, takes Amlodipine 5mg daily, and reports Penicillin allergy which causes hives
- [en-06] (objective, status=unsupported): BP 128/82
- [en-10] (subjective, status=conflicting): Patient reports knee joint stiffness for two weeks, feels rheumatoid arthritis, denies fever or swelling, and takes no pain tablets and reports no allergies
- [en-11] (subjective, status=conflicting): Patient reports itching and red patches on arms for three days, thinks psoriasis, denies fever, and later reports Cephalexin allergy
- [en-12] (subjective, status=conflicting): Patient reports burning sensation while urinating and frequent urge for three days, suspects kidney stone, denies fever, back pain, and allergies
- [en-13] (subjective, status=conflicting): Patient reports stomach cramps since yesterday evening, initially denied diarrhea and later clarified two loose stools this morning, denies vomiting and fever
- [en-14] (subjective, status=conflicting): Patient reports cough for five days, takes Levothyroxine 50mcg daily, initially denied anything else and later clarified Dextromethorphan syrup last night, and later reports Codeine allergy
- [en-15] (subjective, status=conflicting): Patient reports dizziness when standing up for two days, denies chest pain, takes Losartan 50mg daily, and actually barely drank water yesterday and initially stated drank plenty of water
- [en-16] (subjective, status=conflicting): Patient reports headache since yesterday afternoon, denies vomiting and double vision, skipped lunch yesterday, and initially denied medication and corrected to taking Paracetamol 500mg two hours ago
- [en-17] (subjective, status=conflicting): Patient reports fever and runny nose since last week, denies ear pain and allergies
- [hi-00] (subjective, status=unsupported): Patient took no medication and denies vomiting, breathing difficulty, or allergies
- [hi-01] (subjective, status=unsupported): Patient denies chest pain, dizziness, medications, or allergies
- [hi-02] (subjective, status=unsupported): Denies vomiting and allergies
- [hi-02] (objective, status=unsupported): Temperature 100.8 F
- ... (31 more omitted)

## 3. Hinglish Detector Errors (Frozen vs Current)
Counts: frozen_errors=17, current_errors=18
### Frozen Errors (count=17)
- [FP] (english): Please let me know if the rash spreads overnight.
- [FP] (english): The nurse asked me to wait outside the consultation room.
- [FP] (english): Good morning sir, please have a seat by the examination table.
- [FP] (english): Thank you sir for bringing all your previous blood test reports.
- [FP] (english): My pet cat scratched my forearm while we were playing yesterday.
- [FP] (english): Walking my pet dog every evening keeps my blood pressure steady.
- [FP] (english): Our clinic uses the Kam lab format for barcoding routine blood samples.
- [FP] (english): The loud din from the hallway construction made it difficult to sleep.
- [FP] (english): The immunology panel showed negative LE cells with normal complement counts.
- [FP] (english): His recent trip to SE Asia ended without any lingering fever or chills.
- [FP] (english): Pulmonary embolism, often abbreviated PE, was ruled out with a normal scan.
- [FP] (english): Researchers studied the glucose pathway using a standard KO mouse model.
- [FP] (english): The MRI technologist verified the safe SAR limit before starting the scan.
- [FN] (hinglish): Sujan around the left ankle.
- [FN] (hinglish): Jalan after eating spicy food.
- ... (2 more omitted)
### Current Errors (count=18)
- [FN] (hinglish): Bukhar since yesterday evening.
- [FN] (hinglish): Dawai finished two days ago.
- [FN] (hinglish): Chakkar when standing up quickly.
- [FN] (hinglish): Ulti twice after breakfast today.
- [FN] (hinglish): Thoda better after taking rest.
- [FN] (hinglish): Gale sore since early morning.
- [FN] (hinglish): Dard in the lower back.
- [FN] (hinglish): Khansi nonstop during the night.
- [FN] (hinglish): Sujan around the left ankle.
- [FN] (hinglish): Jalan after eating spicy food.
- [FN] (hinglish): Takleef reduced with warm compress.
- [FN] (hinglish): Nahin, missed only yesterday's dose.
- [FN] (hinglish): Raat ko sone se pehle garam paani se garare zaroor karna chahiye.
- [FN] (hinglish): Kal shaam ko hum sab family ke saath dinner karne bahar gaye the.
- [FN] (hinglish): Bacche aaj school se jaldi wapas aa gaye kyunki baarish tez thi.
- ... (3 more omitted)

## 4. Extraction Errors per Category (Strict)
Count: 0 (not run yet or no per-item records)

## 5. Role Labeling Errors (Old vs New)
Count: 0 (not run yet or no per-item records)

