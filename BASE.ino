// подключение сторонних библиотек
#include <Adafruit_INA219.h>
#include <Stepper.h>
#include <Servo.h>

// пины для аналогово выхода 
#define pin_water_1 A0
#define pin_water_2 A1
#define pin_holl A2
#define pin_servo A3
#define pin_usb1 A4
#define pin_usb2 A5

// пины для реле 
#define rl1 11
#define rl2 1
#define rl3 0
#define rl4 12

// создание переменных для вычисления состояния акумулятора
float voltage1 = 0;
float voltage2 = 0;
float current1 = 0;
float current2 = 0;

// создание дополнительных переменных 
const int steper = 2048;
int water1 = 0;
int water2 = 0; 
int holl = 0;
int usb1 = 0;
int usb2 = 0; 


// списки мигания для ошибок 
int er1[5] = {1, 0, 0, 0, 0};
int er2[5] = {1, 1, 0, 0, 0};
int er3[5] = {1, 1, 1, 0, 0};
int er4[5] = {1, 1, 1, 1, 0};
int er5[5] = {1, 1, 1, 1, 1};

// создание тел классов 
Servo myServo;
Stepper myStepper1(steper, 2, 3, 4, 5);
Stepper myStepper2(steper, 6, 7, 8, 9);
Adafruit_INA219 ina219_1(0x40);
Adafruit_INA219 ina219_2(0x41);

void setup() {

  Serial.begin(9600);

  // назначение пинов
  pinMode(pin_holl, INPUT_PULLUP);
  pinMode(pin_usb1, INPUT_PULLUP);
  pinMode(pin_usb2, INPUT_PULLUP);
  pinMode(pin_water_1, INPUT_PULLUP);
  pinMode(pin_water_2, INPUT_PULLUP);  
  pinMode(rl1, OUTPUT);
  pinMode(rl2, OUTPUT);
  pinMode(rl3, OUTPUT);
  pinMode(rl4, OUTPUT);

  //  задаем скорость моторов 
  myStepper1.setSpeed(10);
  myStepper2.setSpeed(10);
  myServo.attach(pin_servo);
  
  
  water1 = analogRead(pin_water_1);

  // проверяем на затопление верхней части
  if (water1 == HIGH){
    
    digitalWrite(rl1, LOW);
    
    problem("затопление верхней части", er1);
    }
  else{
    
    digitalWrite(rl1, HIGH);
    
    }

  // переводим серво и двигатели в первоначальное положение
  myServo.write(0);
  
  myStepper1.step(-50); 
  myStepper2.step(-50);
  
}

void loop() {

  // получаем данные
  voltage1 = ina219_1.getBusVoltage_V();
  current1 = ina219_1.getCurrent_mA() / 1000;
  holl = analogRead(pin_holl);
  water2 = analogRead(pin_water_2);

  
  // ошибка акумулятора станции 
  if(voltage1 < 12.2){
    
    problem("аккумулятора станции", er2);
    
    }

  // проверяем на наличие дрона у зарядки 
  if(holl == HIGH){
    
    delay(200);

    // двойная проверка 
    if(holl == HIGH){

      delay(2000);

      // задейтвуем двигатели и 
      myStepper1.step(100); 
      myStepper2.step(100); 

      // включаем клапана 
      digitalWrite(rl2, HIGH);

      if(water2 == HIGH){
        
        digitalWrite(rl2, LOW);
        digitalWrite(rl3, HIGH);
        delay(2000);

        // если вода ушла 
        if(water2 == LOW){
           
           digitalWrite(rl3, LOW);
           
           // задействуем серво
           myServo.write(180);
           
           // проверяем стыковку
           if(usb1 == HIGH){
           
            // получаем состояние акумулятора для дрона 
            voltage2 = ina219_2.getBusVoltage_V();
            current2 = ina219_2.getCurrent_mA() / 1000;
  
            // ошибка акумулятора дрона  
            if(voltage2 < 12.2){
              problem("аккумулятора дрона", er3);
            }

            // запускаем цикл зарядки 
            digitalWrite(rl4, HIGH);
            while(usb2 == LOW){
              
              delay(4000000); // Зарядка 1 час 6 минут и 40 секунд
             
              }
            
            digitalWrite(rl4, LOW);
            
            myServo.write(0);

            // проверяем стыковку
            if(usb1 == HIGH){
              problem("ошибка стыковки", er5);
              }
            }
          }
        // ошибка давления
        else{
          problem("недостаток давления", er3);
          }
        }
      }
    }
  // ждем дрон 
  else{
    delay(1000);
    }
}

// дополнительная функция для вывода ошибок 
void problem(String error, int er[]){
  while(true){                        // Ожидание исправлении ошибки
    delay(200);
    
    Serial.print("Ошибка: "+ error);  // вывод ошибки
    
    for(int f = 0;f <= 4; f += 1){    // свотовой сигнал для распознования ошибки
      
      if(er[f] == 1){
        digitalWrite(13, HIGH);
        delay(10);
        }
      else{
        digitalWrite(13, LOW);
        delay(10);
        }
      }
    }
  }
