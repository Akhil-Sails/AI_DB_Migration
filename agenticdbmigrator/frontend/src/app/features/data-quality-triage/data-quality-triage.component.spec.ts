import { ComponentFixture, TestBed } from '@angular/core/testing';

import { DataQualityTriage } from './data-quality-triage';

describe('DataQualityTriage', () => {
  let component: DataQualityTriage;
  let fixture: ComponentFixture<DataQualityTriage>;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [DataQualityTriage],
    }).compileComponents();

    fixture = TestBed.createComponent(DataQualityTriage);
    component = fixture.componentInstance;
    await fixture.whenStable();
  });

  it('should create', () => {
    expect(component).toBeTruthy();
  });
});
